FROM node:26-trixie-slim AS base
RUN npm install -g pnpm@12.23.0
# Outside the bind mount
ENV PNPM_CONFIG_STORE_DIR=/var/cache/pnpm-store
WORKDIR /app

FROM base AS dev
# Same UID as the host user: Vite writes src/routeTree.gen.ts to the bind mount
ARG UID=1000
RUN usermod --uid "${UID}" node \
    && mkdir -p /app/node_modules /var/cache/pnpm-store \
    && chown -R node:node /app /var/cache/pnpm-store
USER node
COPY --chown=node:node package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY --chown=node:node . .
EXPOSE 5173
CMD ["pnpm", "dev"]

FROM base AS build
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
RUN pnpm build

FROM nginx:1.30-alpine AS prod
# Only API_* variables are substituted; $host, $uri and the rest are nginx's own
ENV NGINX_ENVSUBST_FILTER=^API_
# Only the built files: drop nginx's own pages
RUN rm -r /usr/share/nginx/html/*
COPY nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
