# DropMyInfo chatgpt-bridge: Sign in with ChatGPT DevKit(비상업 라이선스)을 고정 커밋 소스로 빌드해 쓴다.
# DevKit은 npm에 배포되지 않는다 → 커밋 압축본을 SHA-256으로 검증하고, 설치 스크립트를 막은 채 의존성을 받는다.
FROM node:22.23.3-bookworm-slim AS devkit
ARG DEVKIT_COMMIT=0a36fefeb913055c8c7a1a29b63d82b96b2e841a
ADD --checksum=sha256:b7da19d0f72a3e04312d1a131aebc4c095094a198ffe5e9b78f6c4b5a6907d4b \
    https://github.com/openai/sign-in-with-chatgpt-devkit/archive/${DEVKIT_COMMIT}.tar.gz /tmp/devkit.tar.gz
WORKDIR /devkit
RUN tar xzf /tmp/devkit.tar.gz --strip-components=1 \
 && npm ci --ignore-scripts --no-audit --no-fund \
 && npm run build --workspace packages/local

# 실행에 필요한 것만: packages/local의 실행 의존성(jose·openai·proper-lockfile)과 빌드 결과.
# 빌드 도구(typescript·vite·electron 등)는 실행 이미지에 넣지 않는다(Phase 43, Trivy).
FROM node:22.23.3-bookworm-slim AS devkit-prod
# openai가 쓰는 undici 7.29.1에 HIGH 취약점이 있어 같은 7.x 보안 수정판(7.30.1)으로 바꾼다
WORKDIR /devkit
COPY --from=devkit /tmp/devkit.tar.gz /tmp/devkit.tar.gz
RUN tar xzf /tmp/devkit.tar.gz --strip-components=1 \
 && rm -rf examples \
 && npm ci --omit=dev --ignore-scripts --no-audit --no-fund --workspace packages/local --include-workspace-root=false \
 && rm /tmp/devkit.tar.gz \
 && npm pack undici@7.30.1 --silent --pack-destination /tmp \
 && rm -rf node_modules/undici && mkdir node_modules/undici \
 && tar xzf /tmp/undici-7.30.1.tgz -C node_modules/undici --strip-components=1 && rm /tmp/undici-7.30.1.tgz
COPY --from=devkit /devkit/packages/local/dist /devkit/packages/local/dist

FROM node:22.23.3-bookworm-slim AS app
WORKDIR /app
COPY package.json tsconfig.json ./
RUN npm install --ignore-scripts --no-audit --no-fund --no-save typescript@5.8.3 @types/node@22.15.3
COPY --from=devkit /devkit /devkit
COPY src ./src
COPY test ./test
RUN npx tsc -p tsconfig.json && node --test dist/test/*.test.js

FROM node:22.23.3-bookworm-slim
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/* \
 && rm -rf /usr/local/lib/node_modules/npm /usr/local/bin/npm /usr/local/bin/npx /opt/yarn* /usr/local/bin/yarn /usr/local/bin/yarnpkg
ENV NODE_ENV=production
COPY --from=devkit-prod /devkit /devkit
COPY --from=app /app/dist /app/dist
COPY --from=app /app/package.json /app/package.json
WORKDIR /app
USER node
EXPOSE 8300 17833
CMD ["node", "dist/src/server.js"]
