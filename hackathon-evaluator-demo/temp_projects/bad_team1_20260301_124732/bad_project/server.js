const express = require('express');
const app = express();

// Only has ONE endpoint (not the ones tests expect!)
app.get('/broken', (req, res) => {
    res.json({ error: 'This is broken!' });
});

// NO /health endpoint!
// NO /add endpoint!
// NO /subtract endpoint!

app.listen(3000, () => {
    console.log('Broken server running on port 3000');
});