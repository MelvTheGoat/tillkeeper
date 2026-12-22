# Builds the website. Run it from the main folder: docker build --file web/Dockerfile .
FROM public.ecr.aws/docker/library/node:24-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202 AS build
ENV NEXT_TELEMETRY_DISABLED=1
WORKDIR /site/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY docs /site/docs
COPY results /site/results
COPY schemas /site/schemas
COPY examples /site/examples
COPY llms.txt README.md /site/
COPY web ./
RUN npm run build

# This one has Node and nothing else: no shell, no npm. What is not there cannot have a hole.
FROM gcr.io/distroless/nodejs24-debian13:nonroot@sha256:5fdb66b60fd1637afb585b529db7d4a3c58df77d6deecae93e6fb918844497fe
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3300 PATH=/nodejs/bin
WORKDIR /site/web
COPY --from=build /site/web/.next/standalone /site
COPY --from=build /site/web/.next/static .next/static
COPY --from=build /site/web/public public
EXPOSE 3300
CMD ["server.js"]
