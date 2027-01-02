FROM node:22-bookworm-slim

WORKDIR /app

RUN npm install -g bun@1.3.14

COPY package.json bun.lock ./

RUN bun install --frozen-lockfile

COPY . .

EXPOSE 3000

CMD ["bun", "run", "dev", "--hostname", "0.0.0.0"]