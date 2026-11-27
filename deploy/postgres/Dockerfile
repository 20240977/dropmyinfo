# DropMyInfo DB: pgvector 공식 이미지에 보안 수정을 더한다 (Phase 43, Trivy).
# - 운영체제 패키지는 빌드할 때 최신 보안 수정판으로 올린다.
# - 권한을 낮추는 gosu(오래된 Go로 빌드된 실행 파일)를 util-linux의 setpriv로 바꾼다. 시작 스크립트는 그대로 쓴다.
# - 아래 레이어에 옛 gosu가 남지 않도록 파일 시스템을 한 레이어로 합친다. 그래서 이미지 설정을 다시 적는다.
FROM pgvector/pgvector:0.8.6-pg16 AS patched
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/* \
 && rm -f /usr/local/bin/gosu \
 && printf '%s\n' '#!/bin/sh' \
      '# gosu USER CMD... 와 같은 뜻: 사용자와 그룹을 바꾼 뒤 실행한다' \
      'u="$1"; shift' \
      'exec setpriv --reuid="$u" --regid="$(id -g "$u")" --init-groups -- "$@"' > /usr/local/bin/gosu \
 && chmod 755 /usr/local/bin/gosu \
 && gosu postgres id -u | grep -qx "$(id -u postgres)"

FROM scratch
COPY --from=patched / /
ENV PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/usr/lib/postgresql/16/bin \
    LANG=en_US.utf8 PG_MAJOR=16 PGDATA=/var/lib/postgresql/data
VOLUME /var/lib/postgresql/data
STOPSIGNAL SIGINT
EXPOSE 5432
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["postgres"]
