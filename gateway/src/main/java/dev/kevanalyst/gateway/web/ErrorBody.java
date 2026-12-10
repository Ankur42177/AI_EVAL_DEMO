package dev.kevanalyst.gateway.web;

import java.io.IOException;

import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.http.HttpServletResponse;

/** One JSON shape for every error the gateway produces: {"error": "...", "message": "..."}. */
public record ErrorBody(String error, String message) {

    private static final ObjectMapper JSON = new ObjectMapper();

    /** Filters run before Spring MVC, so they write errors to the raw response themselves. */
    public static void write(HttpServletResponse response, int status, String error, String message)
            throws IOException {
        response.setStatus(status);
        response.setContentType("application/json");
        JSON.writeValue(response.getOutputStream(), new ErrorBody(error, message));
    }
}
