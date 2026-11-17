# Service kuesioner KSS/SP-7 (pilot). Tanpa dependency npm; memakai node:sqlite bawaan Node.
# node:sqlite tidak memerlukan flag sejak Node 22.13; berstatus release candidate sejak 24.15.
FROM node:24-slim

ENV NODE_ENV=production \
    HOST=0.0.0.0 \
    PORT=8787 \
    DB_PATH=/data/questionnaire.sqlite

WORKDIR /app
COPY package.json ./
COPY src ./src
COPY migrations ./migrations
COPY web ./web
COPY scripts/import-pvt.js scripts/link-recording.js ./scripts/

RUN mkdir -p /data && chown node:node /data
USER node
VOLUME ["/data"]
EXPOSE 8787

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD node -e "fetch('http://127.0.0.1:8787/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"

CMD ["node", "src/server.js"]
