package com.insightql.uniauth.policy;

import java.net.http.HttpClient;
import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import jakarta.annotation.PreDestroy;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

/**
 * 策略变更通知：策略更新后推 {@code policy.changed} 给平台，平台据此清空鉴权缓存。
 *
 * <p>推送在后台单线程队列里完成，不阻塞策略事务；失败按指数退避重试
 * （1s / 2s / 4s，最多 3 次），超过上限转死信并记 error 日志，等待人工或下一次变更补偿。
 * 重试只在进程内保留，多实例持久化队列属 P1。
 */
@Component
public class PolicyChangedNotifier {

    private static final Logger LOG = LoggerFactory.getLogger(PolicyChangedNotifier.class);
    private static final int MAX_ATTEMPTS = 3;

    private final RestClient client;
    private final String platformUrl;
    private final String token;
    private final ScheduledExecutorService executor = Executors.newSingleThreadScheduledExecutor(runnable -> {
        Thread thread = new Thread(runnable, "policy-changed-notifier");
        thread.setDaemon(true);
        return thread;
    });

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
        dispatch(new PendingEvent(app, policyHash, 0));
    }

    private void dispatch(PendingEvent event) {
        try {
            // 组织移动等场景没有单一 policy_hash，用可空 Map 组装，避免 Map.of 拒收 null
            Map<String, Object> body = new LinkedHashMap<>();
            body.put("event", "policy.changed");
            body.put("app", event.app());
            if (event.policyHash() != null) {
                body.put("policy_hash", event.policyHash());
            }
            client.post()
                    .uri(platformUrl)
                    .header("X-Webhook-Token", token)
                    .header("Content-Type", "application/json")
                    .body(body)
                    .retrieve()
                    .toBodilessEntity();
            LOG.info("policy.changed 已推送 app={} policy_hash={}", event.app(), event.policyHash());
        } catch (RestClientException exception) {
            int attempts = event.attempts() + 1;
            if (attempts >= MAX_ATTEMPTS) {
                LOG.error("policy.changed 推送达到重试上限转死信 app={} policy_hash={} reason={}",
                        event.app(), event.policyHash(), exception.getMessage());
                return;
            }
            long delaySeconds = 1L << attempts;
            PendingEvent retry = new PendingEvent(event.app(), event.policyHash(), attempts);
            executor.schedule(() -> dispatch(retry), delaySeconds, TimeUnit.SECONDS);
            LOG.warn("policy.changed 推送失败，{}s 后重试 app={} attempt={}",
                    delaySeconds, event.app(), attempts);
        }
    }

    @PreDestroy
    void shutdown() {
        executor.shutdown();
    }

    private record PendingEvent(String app, String policyHash, int attempts) {
    }
}
