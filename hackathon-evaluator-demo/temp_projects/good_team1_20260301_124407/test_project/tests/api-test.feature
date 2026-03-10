Feature: Test Calculator API

Background:
  * url 'http://localhost:3000'

Scenario: Health Check
  Given path '/health'
  When method get
  Then status 200
  And match response.status == 'ok'

Scenario: Test Addition
  Given path '/add'
  And param a = 5
  And param b = 3
  When method get
  Then status 200
  And match response.result == 8

Scenario: Test Subtraction
  Given path '/subtract'
  And param a = 10
  And param b = 4
  When method get
  Then status 200
  And match response.result == 6

Scenario: Test Addition with Zero
  Given path '/add'
  And param a = 0
  And param b = 0
  When method get
  Then status 200
  And match response.result == 0
