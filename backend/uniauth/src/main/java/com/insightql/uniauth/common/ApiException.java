package com.insightql.uniauth.common;

import org.springframework.http.HttpStatus;

/**
 * 可预期的业务异常：HTTP 状态 + 业务码，禁止把堆栈与内部地址带到响应里。
 */
public class ApiException extends RuntimeException {

    private final String code;
    private final HttpStatus status;

    public ApiException(HttpStatus status, String code, String message) {
        super(message);
        this.code = code;
        this.status = status;
    }

    public String getCode() {
        return code;
    }

    public HttpStatus getStatus() {
        return status;
    }
}
