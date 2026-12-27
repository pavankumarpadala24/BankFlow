package dev.bankflow;

import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class LoginTest {
    @Test void sharedKeyPermitsCrossReplicaTokenValidation() throws Exception {
        var appA = new BankFlow();
        var appB = new BankFlow();
        String shared = java.util.Base64.getEncoder().encodeToString(new byte[32]); // test fixture only
        var login = new Login(appA.passwordLogin("maker-fixture", "checker-fixture"),
            appA.jwtEncoder(appA.signingKey(shared)));
        var session = assertInstanceOf(Login.Session.class,
            login.login(new Login.Credentials("maya", "maker-fixture")).getBody());
        assertEquals("maya", appB.jwtDecoder(appB.signingKey(shared)).decode(session.token()).getSubject());
        assertThrows(IllegalStateException.class, () -> appA.signingKey("bad"));
        assertThrows(IllegalStateException.class,
            () -> appA.signingKey(java.util.Base64.getEncoder().encodeToString(new byte[16])));
    }

    @Test void loginsIssueRoleBoundTokens() throws Exception {
        var app = new BankFlow();
        var key = app.signingKey("");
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
