# DropMyInfo 웹: Vite 빌드 → Nginx
FROM node:22.23.3-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginx:1.30.7-alpine
RUN apk upgrade --no-cache
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY security-headers.conf /etc/nginx/security-headers.conf
COPY --from=build /app/dist /usr/share/nginx/html
# root가 아닌 nginx 사용자로 실행한다(Phase 43, Trivy DS002). 8080은 특권 포트가 아니라 바로 열 수 있다.
# pid·임시 파일 위치만 nginx 사용자가 쓸 수 있게 옮긴다.
RUN sed -i 's#^pid .*#pid /tmp/nginx.pid;#' /etc/nginx/nginx.conf  && sed -i '/^user /d' /etc/nginx/nginx.conf  && chown -R nginx:nginx /var/cache/nginx  && touch /tmp/nginx.pid && chown nginx:nginx /tmp/nginx.pid
USER nginx
EXPOSE 8080
