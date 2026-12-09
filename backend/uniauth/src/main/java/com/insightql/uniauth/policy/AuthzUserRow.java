package com.insightql.uniauth.policy;

/**
 * 用户身份极简行：授权只要 id 与 sub，不参与登录。
 */
public class AuthzUserRow {

    private Long id;
    private String sub;
    private Integer status;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public String getSub() {
        return sub;
    }

    public void setSub(String sub) {
        this.sub = sub;
    }

    public Integer getStatus() {
        return status;
    }

    public void setStatus(Integer status) {
        this.status = status;
    }
}
