
const express = require('express');
const app = express();

app.get('/health', (req, res) => {
    res.json({ status: 'ok', message: 'Server is running' });
});

app.get('/add', (req, res) => {
    const a = parseInt(req.query.a) || 0;
    const b = parseInt(req.query.b) || 0;
    res.json({ result: a + b });
});

app.get('/subtract', (req, res) => {
    const a = parseInt(req.query.a) || 0;
    const b = parseInt(req.query.b) || 0;
    res.json({ result: a - b });
});

app.listen(3000, () => {
    console.log('Test server running on port 3000');
});
