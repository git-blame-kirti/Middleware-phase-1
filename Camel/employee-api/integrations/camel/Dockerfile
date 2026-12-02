# Apache Camel 4.22.0 runtime for the Camel POC, so Java/JBang need not be installed on the server.
# Built on the official Apache image (entrypoint = the `camel` CLI, JDK 21, runs as user "ubuntu").
#
#   docker build -t camel-poc integrations/camel
#   docker run --rm --network host -v "$PWD/integrations/camel/evidence:/app/evidence" \
#     -e LAB_SOURCE_CLIENT_ID=mweval -e LAB_SOURCE_CLIENT_SECRET=secret \
#     -e LAB_TARGET_CLIENT_ID=lab-destination -e LAB_TARGET_CLIENT_SECRET=lab-destination-secret camel-poc
#
# Normally started through the "camel" profile of docker-compose.yml, which supplies all of the above.
# Settings (all optional): LAB_SOURCE_URL, LAB_TARGET_URL, LAB_SMTP_HOST, LAB_SMTP_PORT (see application.properties).
# Camel downloads its component jars from Maven Central on first start; compose keeps them in a volume.
ARG CAMEL_VERSION=4.22.0
FROM apache/camel-jbang:${CAMEL_VERSION}

# Starts as root only so the entrypoint can make the mounted ./evidence folder writable (a host folder can belong to
# any uid); the entrypoint then drops to the image's non-root user "ubuntu" before Camel starts.
USER root
RUN mkdir -p /app/evidence && chown -R ubuntu:ubuntu /app
WORKDIR /app
COPY --chown=ubuntu:ubuntu . /app/
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN sed -i 's/\r$//' /usr/local/bin/docker-entrypoint.sh && chmod 755 /usr/local/bin/docker-entrypoint.sh

ENV CAMEL_PORT=8080
HEALTHCHECK --interval=10s --timeout=5s --start-period=240s --retries=30 \
  CMD curl -fsS "http://127.0.0.1:${CAMEL_PORT}/health" || exit 1

ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
CMD ["run", "integration.camel.yaml", "attendance-batch.camel.yaml", "--profile=prod", "--port=8080"]
