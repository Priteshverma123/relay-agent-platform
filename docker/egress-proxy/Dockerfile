# The sandbox network is `internal: true` (no route out). This proxy is the only exit and allows
# only the domains in allowlist.txt (package indexes and the git host); everything else gets 403.
ARG ALPINE_IMAGE=public.ecr.aws/docker/library/alpine:3.20
FROM ${ALPINE_IMAGE}
RUN apk add --no-cache tinyproxy
COPY tinyproxy.conf /etc/tinyproxy/tinyproxy.conf
COPY allowlist.txt /etc/tinyproxy/allowlist.txt
USER nobody
EXPOSE 8888
HEALTHCHECK --interval=5s --timeout=3s --retries=20 CMD pidof tinyproxy >/dev/null || exit 1
CMD ["tinyproxy", "-d", "-c", "/etc/tinyproxy/tinyproxy.conf"]
