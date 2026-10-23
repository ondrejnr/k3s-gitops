FROM node:24-alpine AS tested
WORKDIR /app
COPY server.mjs server.test.mjs ./
RUN node --test server.test.mjs

FROM node:24-alpine
ARG APP_VERSION=1.0.0
ARG VCS_REF=local
ENV NODE_ENV=production APP_VERSION=${APP_VERSION} VCS_REF=${VCS_REF}
LABEL org.opencontainers.image.title="K3s Release" \
      org.opencontainers.image.version=${APP_VERSION} \
      org.opencontainers.image.revision=${VCS_REF}
WORKDIR /app
COPY --from=tested --chown=65532:65532 /app/server.mjs ./
USER 65532:65532
EXPOSE 8080
CMD ["node", "--max-old-space-size=32", "server.mjs"]