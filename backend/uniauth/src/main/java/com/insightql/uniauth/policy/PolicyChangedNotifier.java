package com.insightql.uniauth.policy;

import java.net.http.HttpClient;
import java.time.Duration;
import java.util.Map;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

/**
 * 策略变更通知：策略更新后推 `policy.changed` 给平台，平台据此清空鉴权缓存。
 * 推送失败不影响本次更新（下一次 TTL 过期也会收敛），但要留日志便于排查。
 */
@Component
public class PolicyChangedNotifier {

    private static final Logger LOG = LoggerFactory.getLogger(PolicyChangedNotifier.class);

    private final RestClient client;
    private final String platformUrl;
    private final String token;

    public PolicyChangedNotifier(
            @Value("${uniauth.webhook.platform-url:http://localhost:8080/webhooks}") String platformUrl,
            @Value("${uniauth.webhook.token:dev-webhook-token}") String token) {
        // 必须显式 HTTP/1.1：JDK HttpClient 默认对 http:// 发 h2c 升级，uvicorn 会直接判 400。
        HttpClient httpClient = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(Duration.ofSeconds(2))
                .build();
        this.client = RestClient.builder()
                .requestFactory(new JdkClientHttpRequestFactory(httpClient))
                .build();
        this.platformUrl = platformUrl;
        this.token = token;
    }

    public void notifyPolicyChanged(String app, String policyHash) {
        Map<String, Object> body = Map.of(
                "event", "policy.changed",
                "app", app,
                "policy_hash", policyHash);
        try {
            client.post()
                    .uri(platformUrl)
                    .header("X-Webhook-Token", token)
                    .header("Content-Type", "application/json")
                    .body(body)
                    .retrieve()
                    .toBodilessEntity();
            LOG.info("policy.changed 已推送 app={} policy_hash={}", app, policyHash);
        } catch (RestClientException exception) {
            LOG.warn("policy.changed 推送失败 app={} url={} reason={}",
                    app, platformUrl, exception.getMessage());
        }
    }
}
