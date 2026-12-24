# syntax=docker/dockerfile:1
# Build: docker build -f infra/docker/web.prod.Dockerfile --build-context nginx=infra/docker/nginx frontend
FROM node:22-alpine AS build
WORKDIR /srv
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginx:1.30-alpine
# The base image is rebuilt less often than its packages get security fixes.
RUN apk upgrade --no-cache
COPY --from=nginx nginx.conf.template /etc/nginx/templates/
COPY --from=build /srv/dist /usr/share/nginx/html
# The image's entrypoint writes /tmp/nginx.conf from the template. Only /tmp has to be writable.
ENV API_UPSTREAM=api:8000 NGINX_ENVSUBST_OUTPUT_DIR=/tmp NGINX_ENVSUBST_FILTER=^API_UPSTREAM
USER 101:101
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=5s --retries=3 \
    CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/healthz"]
CMD ["nginx", "-c", "/tmp/nginx.conf", "-g", "daemon off;"]
