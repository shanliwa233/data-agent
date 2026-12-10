package com.insightql.uniauth.config;

import com.insightql.uniauth.auth.AuditedLoginFailureHandler;
import com.insightql.uniauth.auth.AuditedLoginSuccessHandler;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.config.Customizer;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configuration.EnableWebSecurity;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.csrf.CookieCsrfTokenRepository;
import org.springframework.security.web.csrf.CsrfTokenRequestAttributeHandler;
import org.springframework.security.web.util.matcher.AntPathRequestMatcher;

/**
 * 浏览器侧安全链：自定义登录页（认证中心自己的，不是业务系统）、form 登录、JSON 401。
 * 业务系统只做 302 跳转，绝不出现密码表单。
 */
@Configuration
@EnableWebSecurity
public class DefaultSecurityConfig {

    @Bean
    public PasswordEncoder passwordEncoder() {
        return new BCryptPasswordEncoder();
    }

    @Bean
    public SecurityFilterChain defaultSecurityFilterChain(
            HttpSecurity http,
            AuditedLoginSuccessHandler successHandler,
            AuditedLoginFailureHandler failureHandler,
            JsonAuthenticationEntryPoint entryPoint) throws Exception {
        http
                .authorizeHttpRequests(authorize -> authorize
                        .requestMatchers("/", "/login", "/error", "/css/**", "/favicon.ico",
                                "/.well-known/**").permitAll()
                        // 浏览器登出：会话可能已过期，必须匿名可达，否则用户会被卡在 401 JSON 上
                        .requestMatchers("/oauth/end-session").permitAll()
                        // data-scope / audit 允许服务身份进入：控制器内校验 X-Service-Token，缺令牌仍 401/403
                        .requestMatchers("/api/v1/data-scope").permitAll()
                        .requestMatchers("/api/v1/audit/events", "/api/v1/audit/stats").permitAll()
                        .anyRequest().authenticated())
                .formLogin(formLogin -> formLogin
                        .loginPage("/login")
                        .loginProcessingUrl("/login")
                        .successHandler(successHandler)
                        .failureHandler(failureHandler)
                        .permitAll())
                .oauth2ResourceServer(resourceServer -> resourceServer
                        .jwt(Customizer.withDefaults())
                        .authenticationEntryPoint(entryPoint))
                .exceptionHandling(exceptions -> exceptions
                        .defaultAuthenticationEntryPointFor(entryPoint, new AntPathRequestMatcher("/oauth/**"))
                        .defaultAuthenticationEntryPointFor(entryPoint, new AntPathRequestMatcher("/api/**")))
                .csrf(csrf -> csrf
                        // 管理台是同源 SPA：令牌放 Cookie（非 HttpOnly）+ X-XSRF-TOKEN 头，
                        // 用明文 handler 保证「Cookie 值 == 请求头值」，不开 BREACH 的 XOR 编码
                        .csrfTokenRepository(CookieCsrfTokenRepository.withHttpOnlyFalse())
                        .csrfTokenRequestHandler(new CsrfTokenRequestAttributeHandler())
                        // 令牌型接口（平台带 Bearer 调用）与登录/登出不走 CSRF；/api/v1/admin/** 保持开启
                        .ignoringRequestMatchers("/oauth/**", "/api/v1/authz/**", "/api/v1/data-scope",
                                "/api/v1/audit/**", "/webhooks/**", "/login", "/logout"))
                .logout(logout -> logout
                        .logoutUrl("/logout")
                        .logoutSuccessUrl("/login?logout"))
                .headers(headers -> headers
                        .contentSecurityPolicy(csp -> csp.policyDirectives(
                                "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"))
                        .frameOptions(frameOptions -> frameOptions.deny()));
        return http.build();
    }
}
