package com.insightql.uniauth.identity;

/**
 * 接入应用行（uniauth.app）：注册客户端由 Flyway 种子维护，运行时只读。
 */
public class AppRow {

    private Long id;
    private String code;
    private String name;
    private String clientId;
    private String clientSecretHash;
    private String[] redirectUris;
    private String[] scopes;
    private Integer tokenTtl;
    private Integer status;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public String getCode() {
        return code;
    }

    public void setCode(String code) {
        this.code = code;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getClientId() {
        return clientId;
    }

    public void setClientId(String clientId) {
        this.clientId = clientId;
    }

    public String getClientSecretHash() {
        return clientSecretHash;
    }

    public void setClientSecretHash(String clientSecretHash) {
        this.clientSecretHash = clientSecretHash;
    }

    public String[] getRedirectUris() {
        return redirectUris == null ? new String[0] : redirectUris.clone();
    }

    public void setRedirectUris(String[] redirectUris) {
        this.redirectUris = redirectUris == null ? null : redirectUris.clone();
    }

    public String[] getScopes() {
        return scopes == null ? new String[0] : scopes.clone();
    }

    public void setScopes(String[] scopes) {
        this.scopes = scopes == null ? null : scopes.clone();
    }

    public Integer getTokenTtl() {
        return tokenTtl;
    }

    public void setTokenTtl(Integer tokenTtl) {
        this.tokenTtl = tokenTtl;
    }

    public Integer getStatus() {
        return status;
    }

    public void setStatus(Integer status) {
        this.status = status;
    }
}
