package dev.bankflow;

import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class LoginTest {
    @Test void loginsIssueRoleBoundTokens() throws Exception {
        var app = new BankFlow();
        var key = app.signingKey();
        var login = new Login(app.passwordLogin("maker-fixture", "checker-fixture"), app.jwtEncoder(key));
        var decoder = app.jwtDecoder(key);
        assertEquals(401, login.login(new Login.Credentials("maya","invalid")).getStatusCode().value());
        for (String user : new String[]{"maya", "ravi"}) {
            String expected = user.equals("maya") ? "MAKER" : "CHECKER";
            String password = user.equals("maya") ? "maker-fixture" : "checker-fixture";
            var response = login.login(new Login.Credentials(user,password));
            assertEquals(200, response.getStatusCode().value());
            var session = assertInstanceOf(Login.Session.class,response.getBody());
            var token = decoder.decode(session.token());
            assertEquals(user,token.getSubject());
            assertEquals(expected,token.getClaimAsString("role"));
            assertEquals(900L,token.getExpiresAt().getEpochSecond()-token.getIssuedAt().getEpochSecond());
        }
    }
}
