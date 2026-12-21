FROM node:24-alpine
WORKDIR /app
COPY package*.json ./
RUN npm ci --omit=dev && mkdir /data && chown node /data
COPY public ./public
COPY server.js commerce.js catalog.js genie.js interpret.js ./
ENV HOST=0.0.0.0 PORT=3000 DB=/data/twiggy.db
USER node
EXPOSE 3000
CMD ["node","server.js"]
