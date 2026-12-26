FROM node:22-alpine AS build
WORKDIR /src
COPY package.json .
RUN npm install --no-audit --no-fund
COPY angular.json tsconfig.json ./
COPY src src
RUN npm run build
FROM nginx:1.28-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/dist/bankflow/browser/ /usr/share/nginx/html/
