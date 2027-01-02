FROM oven/bun:1
WORKDIR /app

# NEXT_PUBLIC_* vars are inlined into the client bundle at build time,
# so they must be present as ENV when `bun run build` runs.
# docker-compose passes these via build.args.
ARG NEXT_PUBLIC_API_URL=http://localhost:8000
ARG NEXT_PUBLIC_HOST_URL=http://localhost:3000
ENV NEXT_PUBLIC_API_URL=${NEXT_PUBLIC_API_URL}
ENV NEXT_PUBLIC_HOST_URL=${NEXT_PUBLIC_HOST_URL}

COPY package.json bun.lock ./
RUN bun install --frozen-lockfile
COPY . .

RUN bun run build

EXPOSE 3000
CMD ["bun", "run", "start"]