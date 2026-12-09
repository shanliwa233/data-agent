package com.insightql.uniauth.config;

import java.util.Map;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 存活探针：只回服务名与状态，不暴露版本、内部地址与依赖信息。
 */
@RestController
public class RootController {

    @GetMapping("/")
    public Map<String, String> root() {
        return Map.of("service", "uniauth", "status", "ok");
    }
}
