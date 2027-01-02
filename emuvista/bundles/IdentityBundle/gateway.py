"""Configure a standard OIDC gateway for backends with trusted-header login."""


def apache_configuration(identity, upstream, public_url, cookie, header_secret='', *,
                         staff=False, native_api=True):
    provider = f"""    OIDCProviderMetadataURL {identity['discovery_url']}
    OIDCClientID {identity['client_id']}
    OIDCClientSecret {identity['client_secret']}
"""
    apis = """    # These endpoints use the backend's own API credentials.
    <LocationMatch "^/(api/|apirest.php|health_checks/)">
        AuthType None
        Require all granted
        RequestHeader unset X-Authenticated-User
        RequestHeader unset Remote-User
        RequestHeader unset X-Company-SSO
    </LocationMatch>

""" if native_api else ''
    account = ''
    if staff:
        provider = f"""    OIDCMetadataDir /run/staff/{identity['client_id']}
    OIDCDiscoverURL {public_url}/staff/discover
    OIDCSessionInactivityTimeout 1800
    OIDCSessionMaxDuration 28800
    OIDCProviderMetadataRefreshInterval 0
"""
        account = r"""
    ProxyPass /staff/ !
    LuaMapHandler "^/staff/(discover|local|login|switch|logout|signed-out|identity[.]js|me)$" /run/staff/staff.lua handle
    <LocationMatch "^/staff/(discover|local|login|signed-out)$">
        AuthType None
        Require all granted
    </LocationMatch>
    <LocationMatch "^/(office-state|handover$|history-orders$|team-activity$|state|actions/|staff/me)">
        OIDCUnAuthAction 401
    </LocationMatch>
    Header always set Cache-Control "no-store"
"""
        if native_api:
            account += r"""
    <LocationMatch "^/(?!staff/|sso/|api/|apirest[.]php|health_checks/)">
        RequestHeader unset Accept-Encoding
        AddOutputFilterByType SUBSTITUTE text/html
        SubstituteMaxLineLength 16m
        Substitute "s|</body>|<div style='position:fixed;right:16px;bottom:12px;z-index:10000;padding:8px;background:white;border:1px solid #ddd;border-radius:8px'><form data-turbo='false' style='display:inline' method='post' action='/staff/switch'><button>切换账号</button></form> <form data-turbo='false' style='display:inline' method='post' action='/staff/logout'><button>退出本系统</button></form></div></body>|in"
    </LocationMatch>
"""
    value = f'''<VirtualHost *:80>
    ServerName {public_url}
    ProxyPreserveHost On
{provider}    OIDCRedirectURI {public_url}/sso/callback
    OIDCCryptoPassphrase {identity['client_secret']}
    OIDCScope "openid profile email"
    OIDCRemoteUserClaim preferred_username
    OIDCCookie {cookie}
    OIDCSSLValidateServer Off

    <Location />
        AuthType openid-connect
        Require valid-user
        RequestHeader unset X-Authenticated-User
        RequestHeader unset Remote-User
        RequestHeader unset X-Company-SSO
        RequestHeader set X-Authenticated-User "expr=%{{REMOTE_USER}}{(':' + header_secret) if header_secret else ''}"
        RequestHeader set Remote-User "expr=%{{REMOTE_USER}}"
        RequestHeader set X-Company-SSO "{identity['client_secret']}"
    </Location>

{apis}{account}    ProxyPass / {upstream}/
    ProxyPassReverse / {upstream}/
    ErrorLog /proc/self/fd/2
    CustomLog /proc/self/fd/1 combined
</VirtualHost>
'''
    return value
