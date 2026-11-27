# DropMyInfo Tika: 공식 이미지에 운영체제 보안 수정을 더한다 (Phase 43, Trivy).
# 쓰지 않는 pebble(서비스 관리자)을 지우고, 옛 파일이 아래 레이어에 남지 않게 한 레이어로 합친다.
FROM apache/tika:3.3.3.0 AS patched
USER root
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/* \
 && rm -f /usr/bin/pebble

FROM scratch
COPY --from=patched / /
ENV PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin TIKA_VERSION=3.3.3
USER 35002:35002
EXPOSE 9998
ENTRYPOINT ["/bin/sh","-c","exec java -cp \"/tika-server-standard-${TIKA_VERSION}.jar:/tika-extras/*\" org.apache.tika.server.core.TikaServerCli -h 0.0.0.0 $0 $@"]
