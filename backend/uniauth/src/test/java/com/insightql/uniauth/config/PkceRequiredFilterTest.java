package com.insightql.uniauth.config;

import static org.assertj.core.api.Assertions.assertThat;

import com.insightql.uniauth.common.TraceIdFilter;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockFilterChain;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

/**
 * 缺 PKCE 必须 400；合法 S256 请求必须继续走到后续过滤器。
 */
class PkceRequiredFilterTest {

    private final PkceRequiredFilter filter = new PkceRequiredFilter();

    @Test
    void missingChallengeReturnsBadRequest() throws Exception {
        MockHttpServletRequest request = new MockHttpServletRequest("GET", "/oauth/authorize");
        request.setAttribute(TraceIdFilter.TRACE_ID_ATTR, "abc123");
        MockHttpServletResponse response = new MockHttpServletResponse();

        filter.doFilter(request, response, new MockFilterChain());

        assertThat(response.getStatus()).isEqualTo(400);
        assertThat(response.getContentType()).contains("application/json");
        assertThat(response.getContentAsString()).contains("\"code\":\"INVALID_ARGUMENT\"");
        assertThat(response.getContentAsString()).contains("\"trace_id\":\"abc123\"");
    }

    @Test
    void nonS256MethodReturnsBadRequest() throws Exception {
        MockHttpServletRequest request = new MockHttpServletRequest("GET", "/oauth/authorize");
        request.addParameter("code_challenge", "challenge");
        request.addParameter("code_challenge_method", "plain");
        MockHttpServletResponse response = new MockHttpServletResponse();

        filter.doFilter(request, response, new MockFilterChain());

        assertThat(response.getStatus()).isEqualTo(400);
    }

    @Test
    void validS256RequestContinues() throws Exception {
        MockHttpServletRequest request = new MockHttpServletRequest("GET", "/oauth/authorize");
        request.addParameter("code_challenge", "challenge");
        request.addParameter("code_challenge_method", "S256");
        MockHttpServletResponse response = new MockHttpServletResponse();
        MockFilterChain chain = new MockFilterChain();

        filter.doFilter(request, response, chain);

        assertThat(chain.getRequest()).isSameAs(request);
        assertThat(response.getStatus()).isEqualTo(200);
    }
}
