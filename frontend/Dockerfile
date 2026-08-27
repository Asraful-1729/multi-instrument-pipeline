# Pinned to a specific digest, not the floating `20-slim` tag — same
# reproducibility rationale as docker-compose.yml's Postgres pin. To bump
# deliberately: `docker pull node:20-slim`, then
# `docker inspect node:20-slim --format '{{index .RepoDigests 0}}'`.
FROM node@sha256:2cf067cfed83d5ea958367df9f966191a942351a2df77d6f0193e162b5febfc0 AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

# Pinned to a specific digest — same rationale as the build stage above.
# To bump: `docker pull nginx:1.27-alpine`, then
# `docker inspect nginx:1.27-alpine --format '{{index .RepoDigests 0}}'`.
FROM nginx@sha256:65645c7bb6a0661892a8b03b89d0743208a18dd2f3f17a54ef4b76fb8e2f2a10
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 8080
