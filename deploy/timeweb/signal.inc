location = /_pt_quota_internal {
    internal;
    # Nginx checks the parent Content-Length even for a bodyless subrequest.
    client_max_body_size 5m;
    proxy_pass http://unix:/run/privetek-quota/signal.sock:/signal;
    proxy_method GET;
    proxy_pass_request_headers off;
    proxy_pass_request_body off;
    proxy_set_header Content-Length "";
    proxy_set_header X-Peer $remote_addr;
    proxy_set_header X-Mode M;
    proxy_connect_timeout 300ms;
    proxy_send_timeout 500ms;
    proxy_read_timeout 1s;
}
