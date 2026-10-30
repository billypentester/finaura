# syntax=docker/dockerfile:1.7
# Build context: repository root (the web app depends on workspace packages).

FROM node:24.13.1-alpine AS base
RUN npm install --global pnpm@12.6.0
ENV NEXT_TELEMETRY_DISABLED=1

FROM base AS build
WORKDIR /repo
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY apps/web/package.json apps/web/
COPY packages/shared-types/package.json packages/shared-types/
# Cache the pnpm store across builds (BuildKit); the npm registry can be slow.
RUN --mount=type=cache,id=pnpm-store,target=/root/.local/share/pnpm/store \
    pnpm install --frozen-lockfile
COPY apps/web apps/web
COPY packages/shared-types packages/shared-types
RUN pnpm --filter @finura/web build

FROM node:24.13.1-alpine AS runtime
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0
RUN addgroup -S finura && adduser -S finura -G finura
COPY --from=build --chown=finura:finura /repo/apps/web/.next/standalone ./
COPY --from=build --chown=finura:finura /repo/apps/web/.next/static ./apps/web/.next/static
COPY --from=build --chown=finura:finura /repo/apps/web/public ./apps/web/public
USER finura
EXPOSE 3000
CMD ["node", "apps/web/server.js"]
