FROM golang:1.22-alpine AS builder
WORKDIR /src
COPY go.mod go.sum* ./
RUN go mod download
COPY main.go ./
RUN CGO_ENABLED=0 GOOS=linux go build -ldflags="-s -w" -o /onlywhen-relay .

FROM alpine:3.20
RUN apk add --no-cache ca-certificates
COPY --from=builder /onlywhen-relay /usr/local/bin/onlywhen-relay
EXPOSE 8787
ENTRYPOINT ["/usr/local/bin/onlywhen-relay", "-listen", "0.0.0.0:8787"]
