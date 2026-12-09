package com.insightql.uniauth.policy;

/**
 * 数据权限策略行（uniauth.policy）：ABAC 表达式的存储形态。
 * mask_columns 以文本读出（jsonb::text），由求值器解析，避免驱动类型耦合。
 */
public class PolicyRow {

    private Long id;
    private String name;
    private String subjectType;
    private String subjectId;
    private String resource;
    private String effect;
    private String condition;
    private String maskColumns;
    private Integer priority;
    private Integer status;
    private String updatedAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getSubjectType() {
        return subjectType;
    }

    public void setSubjectType(String subjectType) {
        this.subjectType = subjectType;
    }

    public String getSubjectId() {
        return subjectId;
    }

    public void setSubjectId(String subjectId) {
        this.subjectId = subjectId;
    }

    public String getResource() {
        return resource;
    }

    public void setResource(String resource) {
        this.resource = resource;
    }

    public String getEffect() {
        return effect;
    }

    public void setEffect(String effect) {
        this.effect = effect;
    }

    public String getCondition() {
        return condition;
    }

    public void setCondition(String condition) {
        this.condition = condition;
    }

    public String getMaskColumns() {
        return maskColumns;
    }

    public void setMaskColumns(String maskColumns) {
        this.maskColumns = maskColumns;
    }

    public Integer getPriority() {
        return priority;
    }

    public Integer getStatus() {
        return status;
    }

    public void setStatus(Integer status) {
        this.status = status;
    }

    public void setPriority(Integer priority) {
        this.priority = priority;
    }

    public String getUpdatedAt() {
        return updatedAt;
    }

    public void setUpdatedAt(String updatedAt) {
        this.updatedAt = updatedAt;
    }
}
