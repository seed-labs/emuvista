<?php
/** EmuVistaSim physical product delivery for ShopService. Keep the normal storefront and its Payment verification. */
require '/opt/emuvista-shop/marketplace.php';

// Seed through Shop's product factory and retain the exact returned IDs, even for identical titles.
add_filter('pre_update_option_emuvista_initialized', function ($ready) {
    $products = [];
    foreach (em_shop_config()['users'] as $person) {
        if (empty($person['store']['listings'])) continue;
        wp_set_current_user(get_user_by('email', $person['email'])->ID);
        foreach ($person['store']['listings'] as $listing) {
            $id = em_create_product($listing, download: false)['id'];
            $products[$id] = $listing['item'];
            if ($listing['stock'] !== null) {
                $product = wc_get_product($id);
                $product->set_manage_stock(true);
                $product->set_stock_quantity($listing['stock']);
                $product->save();
            }
        }
    }
    wp_set_current_user(0);
    update_option('e40_products', $products);
    return $ready;
});

function em_sim_products() {
    return get_option('e40_products', get_option('e20_products', []));
}

// Only products seeded from this world's map are delivered into a player's inventory.
add_filter('emuvista_external_delivery', function ($delivery, $product) {
    $item = em_sim_products()[$product->get_id()] ?? null;
    if ($item === null) return $delivery;
    return ['delivery' => 'inventory', 'item' => $item, 'stock' => $product->get_stock_quantity()];
}, 10, 2);

// Browser checkout reserves stock natively. Apply the same check before issuing API payment sessions.
add_filter('rest_request_before_callbacks', function ($response, $handler, $request) {
    if (!preg_match('#^/emuvista/v1/orders/(\d+)/checkout$#', $request->get_route(), $match)) return $response;
    $order = wc_get_order((int) $match[1]);
    if ($order && !$order->is_paid() && !$order->get_parent_id() && $order->get_customer_id() === get_current_user_id()) {
        try {
            wc_reserve_stock_for_order($order);
        } catch (Exception $e) {
            return new WP_Error('stock_unavailable', $e->getMessage(), ['status' => 409]);
        }
    }
    return $response;
}, 10, 3);

function em_sim_deliver($id) {
    $order = wc_get_order($id);
    if (!$order || $order->get_parent_id() || !$order->is_paid() || !$order->get_meta('_em_checkout')
        || $order->get_transaction_id() !== $order->get_meta('_em_checkout')) return false;
    if ($order->get_meta('_e40_delivered') || $order->get_meta('_e20_delivered')) return true;
    $products = em_sim_products();
    $items = [];
    foreach ($order->get_items() as $line) {
        $item = $products[$line->get_product_id()] ?? null;
        if ($item === null) continue;
        $items[$item] = ($items[$item] ?? 0) + $line->get_quantity();
    }
    $buyer = $order->get_user();
    if (!$items || !$buyer) return false;
    $delivery = em_shop_config()['delivery'];
    $response = wp_remote_post($delivery['url'], [
        'timeout' => 4, 'headers' => ['X-Shop-Key' => $delivery['key'], 'Content-Type' => 'application/json'],
        'body' => wp_json_encode(['order' => $id, 'buyer' => $buyer->user_login, 'items' => (object) $items,
            'requestId' => $order->get_meta('_em_request'), 'currency' => $order->get_currency()]),
    ]);
    if (wp_remote_retrieve_response_code($response) !== 200) return false;
    $order->update_meta_data('_e40_delivered', true);
    $order->save_meta_data();
    return true;
}
add_action('woocommerce_payment_complete', 'em_sim_deliver', 20);

// A buyer checking paid orders can recover a missed delivery without another payment.
add_filter('rest_post_dispatch', function ($response, $server, $request) {
    if ($request->get_method() !== 'GET' || $request->get_route() !== '/emuvista/v1/orders'
        || $response->get_status() !== 200) return $response;
    $data = $response->get_data();
    foreach ($data['orders'] as &$order) {
        if ($order['paid']) $order['delivered'] = em_sim_deliver($order['id']);
    }
    $response->set_data($data);
    return $response;
}, 10, 3);
