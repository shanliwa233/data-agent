package com.insightql.uniauth;

import org.mybatis.spring.annotation.MapperScan;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.scheduling.annotation.EnableScheduling;

/**
 * 认证中心启动类：唯一对外身份入口，独立库、独立发布。
 */
@SpringBootApplication
@EnableScheduling
@MapperScan({"com.insightql.uniauth.identity", "com.insightql.uniauth.audit", "com.insightql.uniauth.policy"})
public class UniauthApplication {

    public static void main(String[] args) {
        SpringApplication.run(UniauthApplication.class, args);
    }
}
