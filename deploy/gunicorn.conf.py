bind = '127.0.0.1:8001'
workers = 2
worker_class = 'gthread'
threads = 2
timeout = 120
max_requests = 1000
max_requests_jitter = 100
accesslog = '-'
errorlog = '-'
# Trust only the loopback Nginx proxy for forwarded headers.
forwarded_allow_ips = '127.0.0.1'
