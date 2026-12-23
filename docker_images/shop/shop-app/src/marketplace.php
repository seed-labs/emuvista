<?php
/** Plugin Name: Emuvista Marketplace Integration */

defined('ABSPATH') || exit;
function em_shop_config() {
    static $settings;
    return $settings ??= json_decode(file_get_contents('/shop-config/config.json'), true, 512, JSON_THROW_ON_ERROR);
}
function em_payment_request($path, $body = null) {
    $settings = em_shop_config()['payment'];
    $response = wp_remote_request($settings['apiURL'] . $path, [
        'method' => $body === null ? 'GET' : 'POST', 'timeout' => $body === null ? 5 : 120,
        'headers' => ['Authorization' => 'Bearer ' . $settings['secret'], 'Content-Type' => 'application/json'],
        'body' => $body === null ? null : wp_json_encode($body),
    ]);
    if (is_wp_error($response)) throw new Exception('Payment is unavailable: ' . $response->get_error_message());
    $data = json_decode(wp_remote_retrieve_body($response), true);
    if (wp_remote_retrieve_response_code($response) >= 300) throw new Exception($data['errors'][0]['detail'] ?? 'Payment rejected the request');
    return $data;
}
function em_store_id($user = 0) {
    return (int) get_user_meta($user ?: get_current_user_id(), 'multivendorx_active_store', true);
}
// Preserve store filters on both legacy WordPress orders and WooCommerce HPOS.
add_filter('woocommerce_order_data_store_cpt_get_orders_query', function ($query, $arguments) {
    if (!empty($arguments['meta_query'])) $query['meta_query'][] = $arguments['meta_query'];
    return $query;
}, 10, 2);
add_filter('woocommerce_order_data_store_cpt_query_unsupported_args', function ($arguments) {
    return array_values(array_diff($arguments, ['meta_query']));
});
// Vendor management stays scoped. A seller's customer view must also see other stores.
function em_customer_queries() {
    if (!function_exists('MultiVendorX')) return;
    $callback = [MultiVendorX()->abilities, 'multivendorx_get_current_store_items'];
    remove_filter('woocommerce_product_data_store_cpt_get_products_query', $callback, 20);
    remove_filter('woocommerce_orders_table_datastore_get_orders_query', $callback, 20);
}
add_action('wp', 'em_customer_queries', 0);
add_action('rest_api_init', function () {
    $route = $GLOBALS['wp']->query_vars['rest_route'] ?? '';
    if (str_starts_with($route, '/emuvista/v1/') || str_starts_with($route, '/wc/store/')) em_customer_queries();
}, 0);
function em_create_store($name) {
    if (em_store_id()) return em_store_id();
    $name = sanitize_text_field($name);
    if ($name === '') throw new Exception('Enter a name for your store.');
    $store = new \MultiVendorX\Store\Store();
    $store->set('name', $name);
    $store->set('slug', sanitize_title($name) . '-' . get_current_user_id());
    $store->set('status', 'active');
    $id = $store->save();
    \MultiVendorX\Store\StoreUtil::set_primary_owner(get_current_user_id(), $id);
    \MultiVendorX\Store\StoreUtil::add_store_users(['store_id' => $id, 'users' => [get_current_user_id()], 'role_id' => 'store_owner']);
    wp_get_current_user()->set_role('store_owner');
    update_user_meta(get_current_user_id(), 'multivendorx_active_store', $id);
    $store->update_meta('store_email', ['list' => [wp_get_current_user()->user_email], 'primary' => wp_get_current_user()->user_email]);
    return $id;
}
function em_owned_store() {
    $id = em_store_id();
    if (!$id) throw new Exception('Open a store first.');
    if ((int) \MultiVendorX\Store\StoreUtil::get_primary_owner($id) !== get_current_user_id()) {
        throw new Exception('Only the store owner can manage this store.');
    }
    return $id;
}
function em_wallet_details($number) {
    if (!$number) return null;
    return ['name' => em_shop_config()['payment']['groupName'], 'number' => $number, 'currency' => get_woocommerce_currency()];
}
function em_store_result() {
    $store = \MultiVendorX\Store\Store::get_store(em_store_id());
    return ['name' => $store?->get('name'), 'currency' => get_woocommerce_currency(),
        'group' => em_shop_config()['payment']['group'] ?? null,
        'receivingWallet' => em_wallet_details(get_user_meta(get_current_user_id(), 'em_payment_wallet_number', true))];
}
function em_product_fields($product, $data) {
    if (!$product->get_id() || isset($data['title'])) {
        $title = sanitize_text_field($data['title'] ?? '');
        if ($title === '') throw new Exception('Enter a product title.');
        // Keep the download label in sync without changing the file or its access grants.
        $files = $product->get_downloads();
        foreach ($files as $id => $file) {
            if ($file->get_name() === $product->get_name()) {
                $files[$id] = clone $file;
                $files[$id]->set_name($title);
            }
        }
        if ($files) $product->set_downloads($files);
        $product->set_name($title);
    }
    if (isset($data['description'])) {
        $description = wp_kses_post($data['description']);
        $product->set_description($description);
        $product->set_short_description($description);
    }
    if (!$product->get_id() || isset($data['priceMinor'])) {
        $price = $data['priceMinor'] ?? 0;
        if (!is_int($price) || $price <= 0) throw new Exception('Enter a positive price with up to two decimal places.');
        $product->set_regular_price(wc_format_decimal($price / 100, 2));
    }
}
function em_require_wallet() {
    if (!empty(em_shop_config()['payment']) && !get_user_meta(get_current_user_id(), 'em_payment_wallet', true)) {
        throw new Exception('Connect a receiving wallet before publishing a product.');
    }
}
function em_write_content($product, $text) {
    if (!is_string($text) || !preg_match('/\S/u', $text)) throw new Exception('Provide non-empty download text.');
    if (strlen($text) > 65536) throw new Exception('Use download text of at most 64 KiB.');
    $upload = wp_upload_dir();
    $directory = $upload['basedir'] . '/woocommerce_uploads';
    if (!wp_mkdir_p($directory) || !file_put_contents($directory . '/.htaccess', "deny from all\n")) {
        throw new Exception('The shop could not prepare protected download storage.');
    }
    // Keep the WooCommerce download ID so earlier buyers receive subsequent revisions.
    $files = $product->get_downloads();
    $download = new WC_Product_Download();
    $download->set_id(array_key_first($files) ?? wp_generate_uuid4());
    $download->set_name($product->get_name());
    $filename = $product->get_meta('_em_content_file') ?: wp_generate_password(32, false) . '.txt';
    $filename = basename($filename);
    $download->set_file($upload['baseurl'] . '/woocommerce_uploads/' . $filename);
    $product->update_meta_data('_em_content_file', $filename);
    $product->set_downloadable(true);
    $product->set_downloads([$download]);
    // Readers see either the previous text or the complete replacement.
    $temp = tempnam($directory, 'text-');
    if (!$temp || file_put_contents($temp, $text) !== strlen($text) || !rename($temp, $directory . '/' . $filename)) {
        if ($temp) unlink($temp);
        throw new Exception('The shop could not save the download.');
    }
}
// Only a server-side initializer can select another delivery method. REST sellers publish downloads.
function em_create_product($data, bool $download = true) {
    $store = em_owned_store();
    em_require_wallet();
    $product = new WC_Product_Simple();
    em_product_fields($product, $data);
    if ($download) em_write_content($product, $data['content'] ?? '');
    $product->set_status('publish');
    $product->set_virtual(true);
    $product->update_meta_data('multivendorx_store_id', $store);
    $id = $product->save();
    wp_update_post(['ID' => $id, 'post_author' => get_current_user_id()]);
    return em_product_result($product);
}
function em_owned_product($id) {
    $store = em_owned_store();
    $product = wc_get_product($id);
    if (!$product || (int) $product->get_meta('multivendorx_store_id') !== $store
        || !in_array($product->get_status(), ['publish', 'draft'], true)) {
        throw new Exception('Choose a product from your own store.');
    }
    return $product;
}
function em_listed($product) {
    return $product && $product->get_status() === 'publish' && !post_password_required($product->get_id())
        && in_array($product->get_catalog_visibility(), ['visible', 'catalog'], true);
}
function em_has_content($product) {
    if (!$product->is_downloadable()) return false;
    $files = $product->get_downloads();
    if (count($files) !== 1) return false;
    $download = reset($files);
    $filename = basename($download->get_file());
    $path = wp_upload_dir()['basedir'] . '/woocommerce_uploads/' . $filename;
    return $download->get_enabled() && str_ends_with($filename, '.txt') && is_readable($path)
        && filesize($path) <= 65536 && preg_match('/\S/u', file_get_contents($path));
}
function em_external_delivery($product) {
    // Never substitute another delivery method for a missing or damaged download.
    if ($product->is_downloadable()) return [];
    return apply_filters('emuvista_external_delivery', [], $product);
}
function em_can_deliver($product) {
    return em_has_content($product) || em_external_delivery($product);
}
function em_owns_product($product, $buyer) {
    $store = (int) $product->get_meta('multivendorx_store_id');
    return $buyer && $store && (int) \MultiVendorX\Store\StoreUtil::get_primary_owner($store) === (int) $buyer;
}
function em_purchased($product, $buyer) {
    return $buyer && wc_customer_bought_product('', $buyer, $product->get_id());
}
// Apply the same purchase restrictions to WooCommerce carts and the storefront.
add_filter('woocommerce_is_purchasable', function ($allowed, $product) {
    return $allowed && !em_owns_product($product, get_current_user_id()) && em_can_deliver($product);
}, 20, 2);
function em_units_sold($store, $product) {
    // Count only paid vendor orders. WooCommerce also records a parent order for each purchase.
    static $sales = [];
    if (!isset($sales[$store])) {
        $sales[$store] = [];
        $orders = wc_get_orders(['limit' => -1, 'status' => wc_get_is_paid_statuses(),
            'meta_query' => [['key' => 'multivendorx_store_id', 'value' => $store]]]);
        foreach ($orders as $order) {
            foreach ($order->get_items() as $item) {
                $id = $item->get_product_id();
                $sales[$store][$id] = ($sales[$store][$id] ?? 0) + $item->get_quantity();
            }
        }
    }
    return $sales[$store][$product] ?? 0;
}
function em_product_result($product) {
    $store = \MultiVendorX\Store\Store::get_store($product->get_id(), 'product');
    $owner = $store ? \MultiVendorX\Store\StoreUtil::get_primary_owner($store->get_id()) : null;
    $buyer = get_current_user_id();
    $own = $buyer && $buyer === (int) $owner;
    $downloadable = em_has_content($product);
    $delivery = em_external_delivery($product);
    $available = !empty(em_shop_config()['payment']) && $owner && get_user_meta($owner, 'em_payment_wallet', true)
        && $store->get('status') === 'active'
        && em_listed($product) && ($downloadable || $delivery) && $product->is_virtual()
        && $product->is_in_stock() && (float) $product->get_price() > 0;
    $result = ['id' => $product->get_id(), 'title' => $product->get_name(),
        'description' => wp_strip_all_tags($product->get_short_description()),
        'priceMinor' => (int) round($product->get_price() * 100), 'currency' => get_woocommerce_currency(),
        'store' => $store?->get('name'), 'url' => get_permalink($product->get_id()), 'status' => $product->get_status(),
        'downloadable' => $downloadable, 'available' => $available, 'ownStore' => $own,
        'purchased' => em_purchased($product, $buyer)];
    if ($own) $result['sold'] = em_units_sold($store->get_id(), $product->get_id());
    return $result + $delivery;
}
function em_catalog($r, $seller = false) {
    $page = max(1, (int) ($r['page'] ?? 1));
    $query = ['post_type' => 'product', 'post_status' => $seller ? ['publish', 'draft'] : 'publish',
        'paged' => $page, 'posts_per_page' => min(100, max(1, (int) ($r['limit'] ?? 10))),
        'orderby' => 'ID', 'order' => 'DESC', 's' => sanitize_text_field($r['keyword'] ?? '')];
    if ($seller) {
        $query['meta_query'][] = ['key' => 'multivendorx_store_id', 'value' => em_owned_store()];
    } else {
        $query['has_password'] = false;
        $query['tax_query'][] = ['taxonomy' => 'product_visibility', 'field' => 'name',
            'terms' => ['exclude-from-catalog'], 'operator' => 'NOT IN'];
        if (isset($r['store'])) {
            $stores = \MultiVendorX\Store\Store::get_store(sanitize_text_field($r['store']), 'name');
            $ids = array_map(fn($store) => $store->get_id(), $stores ?: []);
            $query['meta_query'][] = ['key' => 'multivendorx_store_id', 'value' => $ids ?: [0], 'compare' => 'IN'];
        }
    }
    foreach (['minPriceMinor' => '>=', 'maxPriceMinor' => '<='] as $field => $comparison) {
        if (isset($r[$field])) {
            $query['meta_query'][] = ['key' => '_price', 'compare' => $comparison, 'type' => 'DECIMAL(20,2)',
                'value' => wc_format_decimal((int) $r[$field] / 100, 2)];
        }
    }
    $results = new WP_Query($query);
    $products = array_map(fn($post) => em_product_result(wc_get_product($post->ID)), $results->posts);
    return ['products' => $products, 'page' => $page, 'more' => $results->max_num_pages > $page,
        'currency' => get_woocommerce_currency()];
}
function em_product_owner($product, $buyer = 0) {
    if (!$product) throw new Exception('Product is unavailable.');
    $store = \MultiVendorX\Store\Store::get_store($product->get_id(), 'product');
    if (!$store || $store->get('status') !== 'active') throw new Exception('This store is not accepting orders.');
    $owner = \MultiVendorX\Store\StoreUtil::get_primary_owner($store->get_id());
    if ($buyer && (int) $owner === (int) $buyer) throw new Exception('You cannot buy from your own store.');
    if (!em_can_deliver($product)) throw new Exception('The product has no available download.');
    $wallet = get_user_meta($owner, 'em_payment_wallet', true);
    if (!$wallet) throw new Exception('Seller must connect a Payment wallet before accepting orders');
    return ['wallet' => $wallet, 'name' => $store->get('name')];
}
// A buyer can open checkout, cancel, or receive a receipt at the same time.
function em_locked_order($order, $action) {
    global $wpdb;
    $lock = 'em-order-' . $order->get_id();
    if (!$wpdb->get_var($wpdb->prepare('SELECT GET_LOCK(%s, 10)', $lock))) throw new Exception('Order is busy. Check the order again shortly.');
    try {
        $order->get_data_store()->read($order);
        return $action($order);
    } finally { $wpdb->get_var($wpdb->prepare('SELECT RELEASE_LOCK(%s)', $lock)); }
}
function em_checkout($order) {
    return em_locked_order($order, 'em_open_checkout');
}
function em_open_checkout($order) {
    if ($order->is_paid()) return ['status' => 'paid'];
    if (!$order->has_status('pending')) throw new Exception('This order is no longer awaiting payment. Check its status.');
    if (empty(em_shop_config()['payment'])) throw new Exception('This shop has no payment service.');
    $settings = em_shop_config()['payment'];
    if ($order->get_currency() !== $settings['currency']) throw new Exception('Shop and payment currency differ');
    // A seller may have changed their receiving wallet since this checkout was opened.
    $checkout = $order->get_meta('_em_checkout');
    if ($checkout) {
        $session = em_payment_request('/checkout/merchants/' . $settings['merchant'] . '/sessions/' . $checkout);
        return em_checkout_link($session, $settings);
    }
    $allocations = [];
    $total = 0;
    foreach ($order->get_items() as $item) {
        $owner = em_product_owner($item->get_product(), $order->get_customer_id());
        $amount = (int) round(($item->get_total() + $item->get_total_tax()) * 100);
        if ($amount <= 0) throw new Exception('Zero-value purchases are not supported by this gateway');
        $wallet = $owner['wallet'];
        if (!isset($allocations[$wallet])) $allocations[$wallet] = ['payee' => $wallet, 'amountMinor' => 0, 'label' => $owner['name']];
        $allocations[$wallet]['amountMinor'] += $amount;
        $total += $amount;
    }
    if ($total !== (int) round($order->get_total() * 100)) throw new Exception('Shipping and fees need a recipient; this gateway currently supports item totals only');
    $return = add_query_arg(['em_return' => $order->get_id(), 'key' => $order->get_order_key()], home_url('/'));
    $session = em_payment_request('/checkout/merchants/' . $settings['merchant'] . '/sessions', [
        'order' => (string) $order->get_id(), 'returnURL' => $return, 'allocations' => array_values($allocations),
    ]);
    $order->update_meta_data('_em_checkout', $session['id']);
    $order->update_meta_data('_em_allocations', array_values($allocations));
    $order->save();
    update_option('em_checkout_' . $session['id'], $order->get_id(), false);
    return em_checkout_link($session, $settings);
}
function em_checkout_link($session, $settings) {
    $origin = $settings['url'];
    if (isset($_SERVER['HTTP_HOST']) && in_array('http://' . $_SERVER['HTTP_HOST'], em_shop_config()['browserOrigins'], true)) $origin = $settings['browserURL'];
    return ['id' => $session['id'], 'status' => $session['status'], 'group' => $settings['group'],
        'url' => $origin . '/checkout/' . $settings['group'] . '/' . $session['id']];
}
function em_confirm($order) {
    if (!$order->has_status(['pending', 'on-hold']) || !$order->get_meta('_em_checkout')) return;
    // Avoid one timeout per open checkout when listing orders during an outage.
    static $unavailable = false;
    if ($unavailable) return 'unknown';
    return em_locked_order($order, function ($order) use (&$unavailable) {
        if (!$order->has_status(['pending', 'on-hold'])) return;
        $settings = em_shop_config()['payment'];
        try {
            $session = em_payment_request('/checkout/merchants/' . $settings['merchant'] . '/sessions/' . $order->get_meta('_em_checkout'));
        } catch (Exception $error) {
            $unavailable = str_starts_with($error->getMessage(), 'Payment is unavailable');
            return 'unknown';
        }
        $status = $session['status'] ?? 'unknown';
        if ($status !== 'paid') {
            if (in_array($status, ['failed', 'cancelled'], true)) $order->update_status($status);
            if (in_array($status, ['processing', 'pending', 'debited'], true) && $order->has_status('pending')) {
                $order->update_status('on-hold', 'Payment submitted. Waiting for the final receipt.');
            }
            return $status;
        }
        $expected = $order->get_meta('_em_allocations');
        $actual = array_map(function ($item) { unset($item['transferId']); return $item; }, $session['allocations']);
        if ($session['order'] !== (string) $order->get_id() || $session['amountMinor'] !== (int) round($order->get_total() * 100)
            || $session['currency'] !== $order->get_currency() || $expected != $actual) throw new Exception('Payment receipt does not match the order');
        $order->payment_complete($session['id']);
        $order->add_order_note('Payment verified against the payment server. Recipients received their order amounts directly.');
        return 'paid';
    });
}
function em_cancel_order($order) {
    if ($order->has_status('cancelled')) return em_order_result($order);
    if (!$order->has_status('pending') || $order->is_paid()) throw new Exception('Only unpaid orders can be cancelled.');
    // Close an existing payment link first. Payment serializes this with the debit.
    if ($checkout = $order->get_meta('_em_checkout')) {
        $merchant = em_shop_config()['payment']['merchant'];
        $session = em_payment_request("/checkout/merchants/$merchant/sessions/$checkout/cancel", []);
        if (($session['status'] ?? '') !== 'cancelled') throw new Exception('Payment has not confirmed cancellation. Check the order.');
    }
    if (!$order->update_status('cancelled', 'Cancelled by the buyer.')) throw new Exception('Check the order before retrying cancellation.');
    return em_order_result($order);
}
// Preserve WooCommerce's system timestamps for syncing. Reminder age uses the world clock.
add_action('woocommerce_before_order_object_save', function ($order) {
    $clock = em_shop_config()['clock'] ?? null;
    if (!$clock || $order->get_id() || $order->get_meta('_em_created')) return;
    static $created;
    if (!$created) {
        $response = wp_remote_get($clock . '/time', ['timeout' => 5]);
        $created = json_decode(wp_remote_retrieve_body($response), true)['time'] ?? null;
        if (!$created || strtotime($created) === false) throw new Exception('The world clock is unavailable. Try again later.');
    }
    $order->update_meta_data('_em_created', $created);
});
function em_order_result($order, $payment_status = null) {
    $items = [];
    foreach ($order->get_items() as $item) {
        $store = \MultiVendorX\Store\Store::get_store($item->get_product_id(), 'product');
        $items[] = ['product' => $item->get_product_id(), 'title' => $item->get_name(), 'quantity' => $item->get_quantity(),
            'store' => $store ? $store->get('name') : '', 'unitMinor' => (int) round($order->get_item_total($item, true) * 100)];
    }
    return ['id' => $order->get_id(), 'status' => $order->get_status(), 'paid' => $order->is_paid(),
        'created' => $order->get_meta('_em_created') ?: $order->get_date_created()?->format(DATE_ATOM),
        'modified' => ($order->get_date_modified() ?? $order->get_date_created())?->getTimestamp() ?? 0,
        'paymentStatus' => $payment_status,
        'amountMinor' => (int) round($order->get_total() * 100), 'currency' => $order->get_currency(), 'items' => $items,
        'buyer' => $order->get_billing_email()];
}
function em_order_page($request, $seller = false) {
    $page = max(1, (int) $request['page']);
    $limit = min(100, max(1, (int) ($request['limit'] ?? 10)));
    $filter = $seller ? ['meta_query' => [['key' => 'multivendorx_store_id', 'value' => em_store_id()]]]
                      : ['customer_id' => get_current_user_id(), 'parent' => 0];
    if ($seller && !em_store_id()) return ['orders' => [], 'page' => $page, 'more' => false];
    $states = ['paid' => wc_get_is_paid_statuses(), 'unpaid' => ['pending'], 'processing' => ['on-hold'], 'cancelled' => ['cancelled'],
               'failed' => ['failed'], 'refunded' => ['refunded']];
    if ($request['status']) {
        if (!isset($states[$request['status']])) throw new Exception('Unknown order status.');
        $filter['status'] = $states[$request['status']];
    }
    $rows = wc_get_orders($filter + ['limit' => $limit + 1, 'offset' => ($page - 1) * $limit,
        'orderby' => $request['sort'] === 'modified' ? 'modified' : 'ID', 'order' => 'DESC']);
    $orders = [];
    foreach (array_slice($rows, 0, $limit) as $row) {
        $status = $seller ? null : em_confirm($row);
        if (isset($filter['status']) && (!$row->has_status($filter['status']) || $status === 'unknown')) continue;
        $orders[] = em_order_result($row, $status);
    }
    return ['orders' => $orders, 'page' => $page, 'more' => count($rows) > $limit];
}
function em_purchase_reminders($cart, $buyer) {
    // Only digital content has a reusable entitlement. Buying more copies is still a choice.
    $products = [];
    foreach ($cart as [$product, $quantity]) {
        if (!em_has_content($product)) continue;
        $id = $product->get_id();
        if (!isset($products[$id])) {
            $products[$id] = ['product' => $id, 'title' => $product->get_name(),
                'quantity' => 0, 'purchased' => em_purchased($product, $buyer)];
        }
        $products[$id]['quantity'] += $quantity;
    }
    if (!$products) return [];
    $open = wc_get_orders(['customer_id' => $buyer, 'parent' => 0, 'status' => ['pending', 'on-hold'],
        'limit' => -1, 'orderby' => 'ID', 'order' => 'DESC']);
    foreach ($open as $order) {
        foreach ($order->get_items() as $item) {
            $id = $item->get_product_id();
            if (isset($products[$id])) $products[$id]['openOrder'] ??= $order->get_id();
        }
    }
    return array_values(array_filter($products, fn($item) =>
        $item['purchased'] || isset($item['openOrder']) || $item['quantity'] > 1));
}
// The browser already has a separate confirmation step. Show a notice without blocking checkout.
function em_cart_reminders() {
    if (!is_user_logged_in() || !WC()->cart) return;
    $cart = array_map(fn($item) => [$item['data'], $item['quantity']], WC()->cart->get_cart());
    foreach (em_purchase_reminders($cart, get_current_user_id()) as $item) {
        $reasons = [];
        if ($item['purchased']) $reasons[] = 'you already own this download';
        if (isset($item['openOrder'])) $reasons[] = 'it is in open order #' . $item['openOrder'];
        if ($item['quantity'] > 1) $reasons[] = 'you selected multiple copies';
        wc_print_notice(esc_html($item['title'] . ' — ' . implode(', ', $reasons) . '. Check before buying again.'), 'notice');
    }
}
add_action('woocommerce_before_cart', 'em_cart_reminders');
add_action('woocommerce_before_checkout_form', 'em_cart_reminders');
// Agent clients authenticate as their own WordPress user. Browser clients use the native cookie and REST nonce.
add_filter('determine_current_user', function ($user) {
    if ($user || !str_contains($_SERVER['REQUEST_URI'] ?? '', '/emuvista/v1/')) return $user;
    $header = $_SERVER['HTTP_AUTHORIZATION'] ?? '';
    if (!str_starts_with($header, 'Basic ')) return $user;
    $credentials = explode(':', base64_decode(substr($header, 6)), 2);
    $result = wp_authenticate($credentials[0], $credentials[1] ?? '');
    return is_wp_error($result) ? $user : $result->ID;
}, 30);
add_action('rest_api_init', function () {
    $register = function ($route, $method, $callback, $public = false) {
        register_rest_route('emuvista/v1', $route, ['methods' => $method,
            'permission_callback' => $public ? '__return_true' : function () { return is_user_logged_in(); },
            'callback' => function ($request) use ($callback) {
                try { return $callback($request); }
                catch (Throwable $error) { return new WP_Error('shop_request_failed', $error->getMessage(), ['status' => 400]); }
            }]);
    };
    $register('/health', 'GET', function () {
        if (!get_option('emuvista_initialized')) throw new Exception('Marketplace initialization is incomplete');
        return ['ready' => true];
    }, true);
    $register('/login', 'POST', function () {
        // Use WordPress's own login session for subsequent REST calls.
        add_action('set_logged_in_cookie', function ($cookie) { $_COOKIE[LOGGED_IN_COOKIE] = $cookie; });
        wp_set_auth_cookie(get_current_user_id());
        return ['email' => wp_get_current_user()->user_email, 'nonce' => wp_create_nonce('wp_rest')];
    });
    $register('/logout', 'POST', function () {
        wp_logout();
        return ['status' => 'signed_out'];
    });
    $register('/catalog', 'GET', 'em_catalog', true);
    $register('/products/(?P<id>\d+)', 'GET', function ($r) {
        $product = wc_get_product($r['id']);
        if (!em_listed($product)) {
            throw new Exception('This item is not listed. Browse the catalog for available products.');
        }
        return em_product_result($product);
    }, true);
    $register('/store', 'GET', 'em_store_result');
    $register('/stores', 'POST', function ($r) {
        if (em_store_id()) throw new Exception('You already have a store. View your store to manage it.');
        em_create_store($r['name']);
        return em_store_result();
    });
    $register('/store/wallet', 'POST', function ($r) {
        em_owned_store();
        $data = $r->get_json_params();
        if (empty($data['account']) || empty($data['token'])) throw new Exception('Sign in to Payment and choose a wallet.');
        return em_connect_wallet($data['token'], $data['account'], $data['confirm'] ?? null);
    });
    $register('/store/products', 'GET', fn($r) => em_catalog($r, true));
    $register('/products', 'POST', function ($r) { return em_create_product($r->get_json_params()); });
    $register('/products/(?P<id>\d+)', 'PATCH', function ($r) {
        $product = em_owned_product($r['id']);
        $data = $r->get_json_params();
        if (!isset($data['priceMinor']) && !isset($data['title']) && !isset($data['description']) && !isset($data['content'])) {
            throw new Exception('Provide a new title, description, price or download text.');
        }
        em_product_fields($product, $data);
        if (isset($data['content'])) {
            if (em_external_delivery($product)) throw new Exception('This product does not support downloads.');
            em_write_content($product, $data['content']);
        }
        $product->save();
        return em_product_result($product);
    });
    $register('/products/(?P<id>\d+)/withdraw', 'POST', function ($r) {
        $product = em_owned_product($r['id']);
        // Keep the product and its files for customers who already bought it.
        $product->set_status('draft');
        $product->save();
        return em_product_result($product);
    });
    $register('/products/(?P<id>\d+)/relist', 'POST', function ($r) {
        $product = em_owned_product($r['id']);
        em_require_wallet();
        if (!em_can_deliver($product)) throw new Exception('Provide non-empty download text.');
        $product->set_status('publish');
        $product->save();
        return em_product_result($product);
    });
    $register('/orders', 'POST', function ($r) {
        if (!is_array($r['items']) || !count($r['items']) || count($r['items']) > 20) throw new Exception('Choose 1 to 20 products');
        $request_id = sanitize_text_field($r['requestId']);
        if (!$request_id) throw new Exception('A unique requestId is required');
        global $wpdb;
        $lock = 'em-order-' . substr(hash('sha256', get_current_user_id() . ':' . $request_id), 0, 48);
        if (!$wpdb->get_var($wpdb->prepare('SELECT GET_LOCK(%s, 10)', $lock))) throw new Exception('Order creation is busy; retry the same requestId');
        try {
            $existing = $wpdb->get_var($wpdb->prepare(
                "SELECT option_value FROM {$wpdb->options} WHERE option_name = %s", $lock));
            if ($existing) {
                $previous = wc_get_order((int) $existing);
                if (!$previous || $previous->get_meta('_em_items') !== $r['items']) {
                    throw new Exception('This order request already has different items. Check your orders.');
                }
                return em_order_result($previous);
            }
            $cart = [];
            $totals = [];
            foreach ($r['items'] as $item) {
                $product = wc_get_product(absint($item['product']));
                $quantity = (int) ($item['quantity'] ?? 1);
                if (!em_listed($product)) throw new Exception('Choose an available virtual product and quantity 1 to 100.');
                $wallet = em_product_owner($product, get_current_user_id())['wallet'];
                if (!$product->is_purchasable() || $product->get_price() <= 0 ||
                    !$product->is_virtual() || !$product->is_in_stock() || !$product->has_enough_stock($quantity) ||
                    $quantity < 1 || $quantity > 100) throw new Exception('Choose an available virtual product and quantity 1 to 100.');
                $totals[$wallet] = ($totals[$wallet] ?? 0) + (int) round($product->get_price() * 100) * $quantity;
                if ($totals[$wallet] > 100000000) throw new Exception('Order exceeds the payment limit for one recipient.');
                $cart[] = [$product, $quantity];
            }
            if ($r['buyAgain'] !== true) {
                $reminders = em_purchase_reminders($cart, get_current_user_id());
                if ($reminders) return ['status' => 'purchase_reminder', 'items' => $reminders];
            }
            $order = wc_create_order(['customer_id' => get_current_user_id()]);
            if (is_wp_error($order)) throw new Exception($order->get_error_message());
            foreach ($cart as [$product, $quantity]) $order->add_product($product, $quantity);
            $order->set_billing_email(wp_get_current_user()->user_email);
            $order->set_currency(get_woocommerce_currency());
            $order->set_payment_method('emuvista');
            $order->set_payment_method_title('Payment wallet or bank card');
            $order->update_meta_data('_em_request', $request_id);
            $order->update_meta_data('_em_items', $r['items']);
            $order->calculate_totals();
            $order->save();
            add_option($lock, $order->get_id(), '', false);
            (new \MultiVendorX\Order\OrderManager())->create_store_orders($order);
            return em_order_result($order);
        } finally { $wpdb->get_var($wpdb->prepare('SELECT RELEASE_LOCK(%s)', $lock)); }
    });
    $owned = function ($id) {
        $order = wc_get_order(absint($id));
        if (!$order || $order->get_customer_id() !== get_current_user_id() || $order->get_parent_id()) throw new Exception('Order does not belong to this buyer');
        return $order;
    };
    $register('/orders/(?P<id>\d+)', 'GET', function ($r) use ($owned) {
        $order = $owned($r['id']);
        return em_order_result($order, em_confirm($order)) + [
            'checkout' => $order->get_meta('_em_checkout'), 'group' => em_shop_config()['payment']['group'] ?? null];
    });
    $register('/orders/(?P<id>\d+)/checkout', 'POST', function ($r) use ($owned) {
        $order = $owned($r['id']);
        $checkout = em_checkout($order);
        return $checkout + ['order' => em_order_result($order, $checkout['status'])];
    });
    $register('/orders/(?P<id>\d+)/cancel', 'POST', function ($r) use ($owned) {
        return em_locked_order($owned($r['id']), 'em_cancel_order');
    });
    $register('/orders', 'GET', fn($r) => em_order_page($r));
    $register('/sales', 'GET', fn($r) => em_order_page($r, true));
    $register('/sales/(?P<id>\d+)', 'GET', function ($r) {
        $order = wc_get_order((int) $r['id']);
        if (!$order || !em_store_id() || (int) $order->get_meta('multivendorx_store_id') !== em_store_id()) {
            throw new Exception('Sale not found for this store.');
        }
        return em_order_result($order);
    });
    $register('/downloads', 'GET', function () {
        $downloads = [];
        foreach (wc_get_customer_available_downloads(get_current_user_id()) as $item) {
            $downloads[] = ['order' => $item['order_id'], 'product' => $item['product_id'], 'name' => $item['download_name'], 'url' => $item['download_url']];
        }
        return ['downloads' => $downloads];
    });
    $register('/downloads/(?P<id>\d+)', 'GET', function ($r) {
        foreach (wc_get_customer_available_downloads(get_current_user_id()) as $item) {
            if ((int) $item['product_id'] !== (int) $r['id']) continue;
            $product = wc_get_product($item['product_id']);
            $download = $product->get_downloads()[$item['download_id']] ?? null;
            if (!$download) continue;
            $upload = wp_upload_dir();
            $filename = basename(parse_url($download->get_file(), PHP_URL_PATH));
            $path = realpath($upload['basedir'] . '/woocommerce_uploads/' . $filename);
            if (!$path || !str_starts_with($path, realpath($upload['basedir'] . '/woocommerce_uploads') . '/')) continue;
            if (filesize($path) > 65536) throw new Exception('Download is too large for a text tool');
            return ['product' => $product->get_id(), 'title' => $product->get_name(), 'content' => file_get_contents($path)];
        }
        throw new Exception('This product is not available in your paid downloads');
    });
    $register('/payment-notification', 'POST', function ($r) {
        $id = get_option('em_checkout_' . sanitize_text_field($r['id']));
        $order = $id ? wc_get_order((int) $id) : null;
        if (!$order || $order->get_meta('_em_checkout') !== $r['id']) throw new Exception('Checkout not found');
        em_confirm($order);
        return ['paid' => $order->is_paid()];
    }, true);
});
add_action('template_redirect', function () {
    if (!isset($_GET['em_return'], $_GET['key'])) return;
    $order = wc_get_order(absint($_GET['em_return']));
    if (!$order || !hash_equals($order->get_order_key(), sanitize_text_field(wp_unslash($_GET['key'])))) wp_die('Order key is invalid');
    try { em_confirm($order); }
    catch (Throwable $error) { wc_add_notice($error->getMessage(), 'error'); }
    wp_safe_redirect($order->get_checkout_order_received_url()); exit;
});
// The seller proves ownership through Payment. Store only the verified wallet ID and public number.
function em_bind_wallet($email, $password, $confirm) {
    $settings = em_shop_config()['payment'];
    $response = wp_remote_post($settings['authURL'] . '/token', ['timeout' => 30, 'body' => [
        'grant_type' => 'password', 'client_id' => 'komunitin-app', 'username' => $email, 'password' => $password,
        'scope' => 'email accounting:read accounting:write',
    ]]);
    if (is_wp_error($response)) throw new Exception('Payment login is unavailable');
    $token = json_decode(wp_remote_retrieve_body($response), true)['access_token'] ?? null;
    if (!$token) throw new Exception('Payment login failed');
    $result = em_connect_wallet($token, null, $confirm);
    if (isset($result['proposedWallet'])) {
        $number = $result['proposedWallet']['number'];
        throw new Exception("Your receiving wallet has not changed. To switch, sign in again and confirm wallet number $number.");
    }
}
function em_connect_wallet($token, $account, $confirm) {
    $settings = em_shop_config()['payment'] ?? null;
    if (!$settings) throw new Exception('This shop is not connected to Payment.');
    // This authenticated endpoint returns only wallets owned by the signed-in user.
    $response = wp_remote_get($settings['apiURL'] . '/checkout/accounts', [
        'headers' => ['Authorization' => 'Bearer ' . $token], 'timeout' => 30,
    ]);
    if (is_wp_error($response)) throw new Exception('Payment wallet lookup failed');
    if (wp_remote_retrieve_response_code($response) !== 200) throw new Exception('Sign in to Payment again to verify the receiving wallet.');
    // Payment calls its public wallet number "name" on this endpoint.
    $accounts = array_column(json_decode(wp_remote_retrieve_body($response), true)['accounts'] ?? [], 'name', 'id');
    if ($account === null && count($accounts) === 1) $account = array_key_first($accounts);
    if ($account === null && $accounts) {
        $account = array_search($confirm, $accounts, true);
        if ($account === false) throw new Exception('Confirm one of your wallet numbers: ' . implode(', ', $accounts));
    }
    if (!is_string($account) || empty($accounts[$account])) throw new Exception('Choose one of your own wallets in the store currency.');
    $number = $accounts[$account];
    $user = get_current_user_id();
    $current = get_user_meta($user, 'em_payment_wallet', true);
    if ($current && $current !== $account && $confirm !== $number) {
        return em_store_result() + ['status' => 'confirmation_required', 'proposedWallet' => em_wallet_details($number)];
    }
    update_user_meta($user, 'em_payment_wallet', $account);
    update_user_meta($user, 'em_payment_wallet_number', $number);
    return em_store_result();
}
add_action('woocommerce_edit_account_form', function () {
    echo '<fieldset><legend>Shop receiving wallet</legend><p>Sign in to Payment once to receive sales in that wallet. The password is not saved.</p>';
    $wallet = em_wallet_details(get_user_meta(get_current_user_id(), 'em_payment_wallet_number', true));
    if ($wallet) echo '<p>Current receiving wallet: ' . esc_html(implode(' ', $wallet)) . '</p>';
    echo '<p><label>Payment email <input name="em_wallet_email" type="email" autocomplete="off"></label></p>';
    echo '<p><label>Payment password <input name="em_wallet_password" type="password" autocomplete="new-password"></label></p>';
    echo '<p><label>Confirm new wallet number (when switching wallets or choosing between several) <input name="em_wallet_confirm" autocomplete="off"></label></p></fieldset>';
});
add_action('woocommerce_save_account_details_errors', function ($errors) {
    if (empty($_POST['em_wallet_email'])) return;
    try {
        em_bind_wallet(sanitize_email(wp_unslash($_POST['em_wallet_email'])), wp_unslash($_POST['em_wallet_password'] ?? ''),
            sanitize_text_field(wp_unslash($_POST['em_wallet_confirm'] ?? '')));
    }
    catch (Throwable $error) { $errors->add('wallet', $error->getMessage()); }
});
add_action('plugins_loaded', function () {
    if (!class_exists('WC_Payment_Gateway')) return;
    class Emuvista_Payment_Gateway extends WC_Payment_Gateway {
        public function __construct() {
            $this->id = 'emuvista'; $this->method_title = 'Payment'; $this->title = 'Payment wallet or bank card';
            $this->description = 'Continue to Payment and choose your balance or a linked bank card.';
            $this->enabled = empty(em_shop_config()['payment']) ? 'no' : 'yes';
            $this->has_fields = false; $this->supports = ['products'];
        }
        public function process_payment($order_id) {
            try {
                $checkout = em_checkout(wc_get_order($order_id));
                return ['result' => 'success', 'redirect' => $checkout['url']];
            } catch (Throwable $error) { wc_add_notice($error->getMessage(), 'error'); return ['result' => 'failure']; }
        }
    }
    add_filter('woocommerce_payment_gateways', function ($gateways) { $gateways[] = 'Emuvista_Payment_Gateway'; return $gateways; });
}, 20);

add_action('phpmailer_init', function ($mailer) {
    $mail = em_shop_config()['mail'] ?? null;
    if (!$mail) return;
    $mailer->isSMTP(); $mailer->Host = $mail['host']; $mailer->Port = $mail['port'];
    $mailer->SMTPAuth = true; $mailer->Username = $mail['username']; $mailer->Password = $mail['password'];
    $mailer->SMTPSecure = ''; $mailer->SMTPAutoTLS = false;
    $mailer->setFrom($mail['username'], 'Town Marketplace');
});

add_action('woocommerce_thankyou_emuvista', function ($id) {
    $order = wc_get_order($id);
    echo '<p><strong>' . ($order->is_paid() ? 'Payment verified. Your order is paid.' : 'Payment has not been confirmed. This order is awaiting payment.') . '</strong></p>';
});
