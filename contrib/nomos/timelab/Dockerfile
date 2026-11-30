# Nomos Time Lab in a container: a private Nomos network with a sped-up clock.
#
#   docker compose -f contrib/nomos/timelab/docker-compose.yml up --build
#
# Build context is the repository root. Stage 1 compiles nomosd and nomos-cli;
# stage 2 is a small runtime with Python for the lab, its CPU miners and the dashboard.
FROM ubuntu:24.04 AS build
ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential libtool autotools-dev automake autoconf pkg-config bsdmainutils python3 \
        libevent-dev libboost-system-dev libboost-filesystem-dev libboost-thread-dev \
        libdb5.3++-dev libsqlite3-dev libfmt-dev libssl-dev ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /nomos
COPY . .
ARG JOBS=4
RUN ./autogen.sh \
    && ./configure --without-gui --with-incompatible-bdb --disable-tests --disable-bench \
        --disable-fuzz-binary --disable-man --without-miniupnpc --without-natpmp \
    && make -j"${JOBS}" -C src nomosd nomos-cli \
    && strip src/nomosd src/nomos-cli

FROM ubuntu:24.04
ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 libevent-2.1-7t64 libevent-pthreads-2.1-7t64 libboost-filesystem1.83.0 \
        libboost-thread1.83.0 libdb5.3++ libsqlite3-0 libfmt9 libssl3t64 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1100 nomos \
    && mkdir /data && chown nomos:nomos /data
COPY --from=build /nomos/src/nomosd /nomos/src/nomos-cli /usr/local/bin/
COPY contrib/nomos/launcher /opt/nomos/launcher
COPY contrib/nomos/dashboard /opt/nomos/dashboard
COPY contrib/nomos/timelab /opt/nomos/timelab
USER nomos
VOLUME /data
EXPOSE 8650
ENV TIMELAB_DATADIR=/data TIMELAB_DASHBOARD_BIND=0.0.0.0 PYTHONUNBUFFERED=1
ENTRYPOINT ["python3", "/opt/nomos/timelab/timelab.py", "--nomosd", "/usr/local/bin/nomosd"]
