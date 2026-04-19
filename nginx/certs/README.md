# TLS 证书说明

此目录用于存放 Nginx TLS 证书文件。生产环境请使用正式 CA 签发的证书；开发/测试环境可使用以下命令生成自签名证书：

```bash
openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
  -keyout server.key -out server.crt \
  -subj "/CN=localhost"
```

生成后将 `server.crt` 和 `server.key` 放置在本目录下，Nginx 容器会通过 volume 挂载读取它们。

> **注意**：`server.key` 为私钥，请勿提交到版本控制系统。`.gitignore` 中已排除 `*.key` 和 `*.crt`。
