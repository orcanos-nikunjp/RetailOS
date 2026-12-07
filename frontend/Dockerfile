# syntax=docker/dockerfile:1.7
# Builds the web app and serves it with Caddy, which also terminates HTTPS and proxies /api to the API.
FROM node:24-alpine AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM caddy:2-alpine
COPY --from=build /web/dist /srv
COPY Caddyfile /etc/caddy/Caddyfile
