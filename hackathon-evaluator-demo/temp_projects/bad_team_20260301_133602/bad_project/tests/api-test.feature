Feature: Test Bad API

Scenario: Health Check Should Fail
  Given url 'http://localhost:3000'
  When path '/health'
  When method get
  Then status 200