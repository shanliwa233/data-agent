package com.insightql.uniauth.identity;

import java.sql.Array;
import java.sql.CallableStatement;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import org.apache.ibatis.type.BaseTypeHandler;
import org.apache.ibatis.type.JdbcType;
import org.apache.ibatis.type.MappedJdbcTypes;
import org.apache.ibatis.type.MappedTypes;

/**
 * PostgreSQL text[] 与 String[] 的映射：回调地址、scope 列表等数组列专用。
 */
@MappedTypes(String[].class)
@MappedJdbcTypes(JdbcType.ARRAY)
public class StringArrayTypeHandler extends BaseTypeHandler<String[]> {

    @Override
    public void setNonNullParameter(PreparedStatement statement, int index, String[] parameter, JdbcType jdbcType)
            throws SQLException {
        statement.setArray(index, statement.getConnection().createArrayOf("text", parameter));
    }

    @Override
    public String[] getNullableResult(ResultSet resultSet, String columnName) throws SQLException {
        return toArray(resultSet.getArray(columnName));
    }

    @Override
    public String[] getNullableResult(ResultSet resultSet, int columnIndex) throws SQLException {
        return toArray(resultSet.getArray(columnIndex));
    }

    @Override
    public String[] getNullableResult(CallableStatement statement, int columnIndex) throws SQLException {
        return toArray(statement.getArray(columnIndex));
    }

    private static String[] toArray(Array array) throws SQLException {
        if (array == null) {
            return new String[0];
        }
        Object value = array.getArray();
        return value instanceof String[] values ? values : new String[0];
    }
}
