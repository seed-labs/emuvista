FROM node:24-bookworm-slim@sha256:dc26ae92c9fb15cf6b1d63e20f0944b2efe0f115b20e00be48fb23fceb061c54 AS dependencies
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --no-fund --no-audit --fetch-retries=4

FROM dependencies AS build
COPY src/ src/
RUN npm run build

FROM nginx:stable-bookworm
COPY --from=build /build/dist/ /usr/share/nginx/html/assets/
COPY wallet.html desk.html /usr/share/nginx/html/
COPY nginx.conf /etc/nginx/conf.d/default.conf
