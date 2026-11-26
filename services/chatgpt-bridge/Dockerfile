# DropMyInfo chatgpt-bridge: Sign in with ChatGPT DevKit(비상업 라이선스)을 고정 커밋 소스로 빌드해 쓴다.
# DevKit은 npm에 배포되지 않는다 → 커밋 압축본을 SHA-256으로 검증하고, 설치 스크립트를 막은 채 의존성을 받는다.
FROM node:22.12.0-bookworm-slim AS devkit
ARG DEVKIT_COMMIT=0a36fefeb913055c8c7a1a29b63d82b96b2e841a
ADD --checksum=sha256:b7da19d0f72a3e04312d1a131aebc4c095094a198ffe5e9b78f6c4b5a6907d4b \
    https://github.com/openai/sign-in-with-chatgpt-devkit/archive/${DEVKIT_COMMIT}.tar.gz /tmp/devkit.tar.gz
WORKDIR /devkit
RUN tar xzf /tmp/devkit.tar.gz --strip-components=1 \
 && npm ci --ignore-scripts --no-audit --no-fund \
 && npm run build --workspace packages/local

FROM node:22.12.0-bookworm-slim AS app
WORKDIR /app
COPY package.json tsconfig.json ./
RUN npm install --ignore-scripts --no-audit --no-fund --no-save typescript@5.8.3 @types/node@22.15.3
COPY --from=devkit /devkit /devkit
COPY src ./src
COPY test ./test
RUN npx tsc -p tsconfig.json && node --test dist/test/*.test.js

FROM node:22.12.0-bookworm-slim
ENV NODE_ENV=production
COPY --from=devkit /devkit /devkit
COPY --from=app /app/dist /app/dist
COPY --from=app /app/package.json /app/package.json
WORKDIR /app
USER node
EXPOSE 8300 17833
CMD ["node", "dist/src/server.js"]
