# syntax=docker/dockerfile:1
FROM node:22-alpine
WORKDIR /srv
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY . .
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
