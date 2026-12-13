FROM nginxinc/nginx-unprivileged:1.29-alpine
USER root
# A new OS_REFRESH value reruns the upgrade instead of reusing the cache.
ARG OS_REFRESH
RUN apk upgrade --no-cache
USER 101
COPY web-ui/nginx.conf.template /etc/nginx/templates/default.conf.template
COPY web-ui/public /usr/share/nginx/html
ENV GATEWAY_URL=http://gateway-auth:8080
EXPOSE 8080
