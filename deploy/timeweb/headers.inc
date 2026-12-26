# In each upstream location via the common include. Replace the old XFF directive.
auth_request /_pt_quota_internal;
auth_request_set $pt_proof $upstream_http_x_quota_proof;
auth_request_set $pt_legacy $upstream_http_x_legacy;
proxy_pass_request_headers off;
proxy_set_header X-PriveTek-Quota $pt_proof;
proxy_set_header X-Forwarded-For $pt_legacy;
proxy_hide_header X-PriveTek-Quota;
proxy_set_header Origin $http_origin;
proxy_set_header Cookie $http_cookie;
proxy_set_header X-CSRF-Token $http_x_csrf_token;
proxy_set_header Content-Type $http_content_type;
proxy_set_header Accept $http_accept;
proxy_set_header Sec-Fetch-Site $http_sec_fetch_site;
proxy_set_header DNT $http_dnt;
proxy_set_header Sec-GPC $http_sec_gpc;
proxy_set_header Authorization $http_authorization;
proxy_set_header X-Webhook-Secret $http_x_webhook_secret;
