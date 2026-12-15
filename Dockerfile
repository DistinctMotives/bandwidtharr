FROM --platform=$BUILDPLATFORM cgr.dev/chainguard/apko:latest AS apko

# apko only downloads and unpacks packages, so it runs on the build host and
# cross-builds the target arch's rootfs -- no QEMU emulation needed.
FROM --platform=$BUILDPLATFORM cgr.dev/chainguard/wolfi-base:latest AS rootfs
ARG TARGETARCH
COPY --from=apko /usr/bin/apko /usr/bin/apko
COPY apko.yaml /work/apko.yaml
RUN apko build-minirootfs --build-arch "$TARGETARCH" /work/apko.yaml /tmp/rootfs.tar \
    && mkdir /rootfs \
    && tar -xf /tmp/rootfs.tar -C /rootfs

# Distroless: Python + requests + CA certs, no shell or package manager.
FROM scratch
COPY --from=rootfs /rootfs/ /
ENV PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
WORKDIR /app
COPY --chown=1000:1000 bandwidtharr/ ./bandwidtharr/
USER 1000:1000

# Placed after the expensive layers above (rootfs build, code
# copy) so it changing on every commit doesn't bust their cache -- those
# layers only actually change when their own inputs do.
ARG GIT_SHA=""
ENV GIT_SHA=$GIT_SHA

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD ["python3.13", "-c", "import os,urllib.request; urllib.request.urlopen('http://localhost:' + os.environ.get('WEB_PORT','80') + '/api/state', timeout=3)"]

CMD ["python3.13", "-m", "bandwidtharr.main"]
