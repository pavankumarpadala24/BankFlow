FROM node:22-alpine AS build
WORKDIR /src
COPY package.json .
RUN npm install --no-audit --no-fund
COPY angular.json tsconfig.json ./
COPY src src
RUN npm run build
# Install patched Alpine packages rather than relying on a stale Nginx image layer.
FROM alpine:3.23
RUN apk upgrade --no-cache && apk add --no-cache nginx \
    && addgroup -g 10001 bankflow && adduser -D -H -u 10001 -G bankflow bankflow \
    && mkdir -p /etc/nginx/conf.d /usr/share/nginx/html
COPY nginx-main.conf /etc/nginx/nginx.conf
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/dist/bankflow/browser/ /usr/share/nginx/html/
USER 10001:10001
CMD ["nginx","-g","daemon off;"]
