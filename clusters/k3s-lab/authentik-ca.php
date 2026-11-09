<?php
add_filter('http_request_args', static function ($args, $url) {
    $host = wp_parse_url($url, PHP_URL_HOST);
    $path = wp_parse_url($url, PHP_URL_PATH);

    if ($host === '192.168.93.10' && is_string($path) && strpos($path, '/auth/') === 0) {
        $args['sslcertificates'] = '/run/oidc-ca/ca.crt';
    }

    return $args;
}, 10, 2);