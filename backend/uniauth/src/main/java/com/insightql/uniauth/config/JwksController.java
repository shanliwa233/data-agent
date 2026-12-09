package com.insightql.uniauth.config;

import java.util.Map;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 公钥发布端点（P1-34）：只返回公钥，不含私钥参数 d。
 *
 * <p>SAS 的 jwk-set 过滤器在自定义 `.well-known` 路径下未生效，这里显式暴露同一份
 * {@link RotatingJwkSource} 的公钥集合，保证轮换后平台侧能按 kid 取到新旧公钥。
 */
@RestController
public class JwksController {

    private final RotatingJwkSource keys;

    public JwksController(RotatingJwkSource keys) {
        this.keys = keys;
    }

    @GetMapping("/.well-known/jwks.json")
    public Map<String, Object> jwks() {
        return keys.publicJwkSet().toJSONObject();
    }
}
