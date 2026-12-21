-- No passwords or tokens are handled here. Keycloak hosts both login forms.
local apps = { @HOSTS@ }
local issuer = "@ISSUER@"

local function encode(text)
    return (text:gsub("([^%w%-%._~])", function(c) return string.format("%%%02X", c:byte()) end))
end

local function redirect(r, path)
    r.headers_out["Location"] = path
    return 303
end

local function marker(r, value)
    -- A preference only. Authentication and local session revocation belong to mod_auth_openidc.
    local ttl = value == "" and 0 or 28800
    r.err_headers_out["Set-Cookie"] = "staff_choice=" .. value ..
        "; Max-Age=" .. ttl .. "; Path=/; HttpOnly; SameSite=Lax"
end

function handle(r)
    local app = apps[r.hostname]
    if not app then return 400 end
    local origin = "http://" .. r.hostname
    local path = r.uri:sub(8)
    local args = r:parseargs()
    local home = args.office == "1" and "/office" or "/"
    if path == "identity.js" then
        r.content_type = "application/javascript"
        r:puts([[fetch('/staff/me').then(r=>r.text()).then(name=>{
            document.querySelector('#employee').textContent = name.toUpperCase();
        });
        window.addEventListener('pageshow',e=>{if(e.persisted)location.reload()});]])
        return apache2.OK
    elseif path == "me" then
        r.content_type = "text/plain"
        r:puts(r.user or "")
        return apache2.OK
    elseif path == "logout" or path == "switch" then
        if r.method ~= "POST" or r.headers_in["Origin"] ~= origin then return 403 end
        -- Native apps finish the POST on their own origin. The user then
        -- chooses the provider in a separate navigation.
        local chooser = path == "switch" and (app.name == "company-projects" or app.name == "company-helpdesk")
        marker(r, path == "switch" and not chooser and "switch" or "out")
        local after = chooser and "/staff/signed-out?switch=1" or
                      (path == "switch" and home or "/staff/signed-out")
        if home == "/office" and path == "logout" then after = after .. "?office=1" end
        return redirect(r, "/sso/callback?logout=" .. encode(origin .. after))
    elseif path == "signed-out" then
        r.content_type = "text/html; charset=utf-8"
        local suffix = home == "/office" and "?office=1" or ""
        local title = args.switch == "1" and "切换账号" or "已退出本系统"
        r:puts([[<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>选择登录方式</title>
<style>body{background:#f2f6fc;font:16px system-ui;color:#132f54}main{padding:36px;margin:14vh auto;background:white;
max-width:400px;border-radius:14px}a{display:block;text-align:center;text-decoration:none;color:white;background:#1767cf;
padding:12px;border-radius:8px;margin-top:14px}a+a{background:#edf5ff;color:#1654a2}p{color:#546782}</style>
<main>企业仿真 · ]] .. app.label .. [[<h1>]] .. title .. [[</h1><p>其他系统仍保持各自的登录状态。</p>
<a href="/staff/login]] .. suffix .. [[">统一身份登录</a><a href="/staff/local]] .. suffix ..
[[">系统账号登录</a></main></html>]])
        return apache2.OK
    elseif path == "login" or path == "local" then
        marker(r, path == "local" and "local" or "switch")
        return redirect(r, home)
    elseif path ~= "discover" then
        return 404
    end

    local target = args.target_link_uri or ""
    if target:sub(1, #origin + 1) ~= origin .. "/" or not args.x_csrf then return 400 end
    local choice = ("; " .. (r.headers_in["Cookie"] or "")):match(";%s*staff_choice=(%a+)")
    if choice == "out" then
        return redirect(r, "/staff/signed-out" .. (target == origin .. "/office" and "?office=1" or ""))
    end
    local realm = choice == "local" and app.name or "company"
    local dest = "/sso/callback?iss=" .. encode(issuer .. "/realms/" .. realm) ..
        "&target_link_uri=" .. encode(target) .. "&method=GET&x_csrf=" .. encode(args.x_csrf)
    if choice == "switch" or choice == "local" then
        dest = dest .. "&auth_request_params=prompt%3Dlogin"
        marker(r, "")
    end
    return redirect(r, dest)
end
