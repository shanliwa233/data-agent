package com.insightql.uniauth.config;

import jakarta.servlet.http.HttpServletRequest;
import org.springframework.http.MediaType;
import org.springframework.security.web.csrf.CsrfToken;
import org.springframework.stereotype.Controller;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.ResponseBody;

/**
 * 认证中心自己的登录页：只收账号密码，不向业务系统暴露。
 * 表单带 CSRF token，登录成功走 saved request 回到 /oauth/authorize。
 */
@Controller
public class LoginController {

    private static final String PAGE = """
            <!doctype html>
            <html lang="zh-CN">
            <head>
              <meta charset="utf-8"/>
              <meta name="viewport" content="width=device-width, initial-scale=1"/>
              <title>UniAuth · 统一认证</title>
              <link rel="stylesheet" href="/css/login.css"/>
            </head>
            <body>
              <main class="login-card">
                <p class="brand">UniAuth</p>
                <h1>统一身份认证</h1>
                <p class="sub">InsightQL 平台不保存密码，登录后 302 回到业务页。</p>
                __ERROR__
                <form method="post" action="/login">
                  <label>登录名
                    <input name="username" autocomplete="username" required autofocus/>
                  </label>
                  <label>密码
                    <input name="password" type="password" autocomplete="current-password" required/>
                  </label>
                  <input type="hidden" name="_csrf" value="__CSRF__"/>
                  <button type="submit">登录</button>
                </form>
                <p class="foot">仅限内部员工使用，登录行为全部记入审计。</p>
              </main>
            </body>
            </html>
            """;

    @GetMapping("/login")
    @ResponseBody
    public org.springframework.http.ResponseEntity<String> login(HttpServletRequest request) {
        String errorBlock = request.getParameter("error") == null
                ? ""
                : "<p class=\"error\">登录失败：账号或密码错误，连续 5 次将锁定 15 分钟。</p>";
        String csrfToken = csrfToken(request);
        return org.springframework.http.ResponseEntity.ok()
                .contentType(MediaType.TEXT_HTML)
                .body(PAGE.replace("__ERROR__", errorBlock).replace("__CSRF__", csrfToken));
    }

    private static String csrfToken(HttpServletRequest request) {
        Object attribute = request.getAttribute(CsrfToken.class.getName());
        if (attribute instanceof CsrfToken token) {
            return token.getToken();
        }
        return "";
    }
}
