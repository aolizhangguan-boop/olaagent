# 域名查询

查询域名的 DNS 解析记录：A/AAAA/CNAME/MX/NS/TXT（需网络）

## 安装
`olaagent plugins install domain-lookup`

## 用法
对 ola 说：「查一下 example.com 的 DNS 解析」。
返回 A/AAAA/CNAME/MX/NS/TXT 记录。

## 说明
- 需要联网；断网时会明确报错，不会编造结果。
