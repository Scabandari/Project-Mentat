# syntax=docker/dockerfile:1.7
FROM node:22-alpine AS base
RUN corepack enable
WORKDIR /app

FROM base AS deps
COPY package.json pnpm-lock.yaml ./
RUN --mount=type=cache,id=pnpm,target=/root/.local/share/pnpm/store pnpm install --frozen-lockfile

# ---------- dev: Vite dev server, source mounted ----------
FROM deps AS dev
COPY . .
EXPOSE 5173
CMD ["pnpm", "dev"]

# ---------- build ----------
FROM deps AS build
COPY . .
RUN pnpm build

# ---------- prod: nginx serving the SPA + proxying /api ----------
FROM nginx:1.27-alpine AS prod
COPY --from=build /app/dist /usr/share/nginx/html

# ---------- cloudrun: nginx serving the SPA behind basic auth, proxying /api to the home server ----------
# Build: docker build --target cloudrun --build-context nginxconf=nginx frontend   (make cloud-deploy)
FROM nginx:1.27-alpine AS cloudrun
ENV NGINX_RESOLVER=169.254.169.254 \
    NGINX_UPSTREAM_CA=/etc/ssl/certs/ca-certificates.crt
RUN rm -f /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
COPY --from=nginxconf cloudrun.conf.template /etc/nginx/templates/default.conf.template
COPY --from=nginxconf --chmod=755 cloudrun-entrypoint.sh /cloudrun-entrypoint.sh
EXPOSE 8080
ENTRYPOINT ["/cloudrun-entrypoint.sh"]
CMD ["nginx", "-g", "daemon off;"]
