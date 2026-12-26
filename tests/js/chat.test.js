// What the page sends with each question.
const assert = require('node:assert');
const test = require('node:test');
const { loadPage, reply } = require('./page.js');

// A page whose nth answer is "An [[1]]". Options may change what the nth reply is.
function openChat({ failed = [], unanswered = [], ratingFails = false } = {}) {
  const sent = [];
  const rated = [];
  const { find } = loadPage(async (url, options) => {
    if (url === '/api/confidence') {
      rated.push(sent.length);
      if (ratingFails) throw new Error('down');
      return reply({ confidence: null });
    }
    if (url !== '/api/chat') return reply({ documents: [] });
    sent.push(JSON.parse(options.body));
    const n = sent.length;
    if (failed.includes(n)) return reply({ message: 'boom' }, false);
    return reply({ answered: !unanswered.includes(n), answer: `A${n} [[1]]`, sources: [] });
  });
  const ask = async (question) => {
    find('#chatInput').value = question;
    find('#sendBtn').listeners.click();
    await new Promise((resolve) => setImmediate(() => setImmediate(resolve)));
  };
  return { ask, sent, rated };
}

test('history has earlier messages, without citation markers', async () => {
  const { ask, sent } = openChat();
  await ask('q1');
  await ask('q2');
  assert.deepEqual(sent[0].conversation_history, []);
  assert.deepEqual(sent[1].conversation_history, [
    { role: 'user', content: 'q1' }, { role: 'assistant', content: 'A1' },
  ]);
});

test('error messages are not sent as history', async () => {
  const { ask, sent } = openChat({ failed: [1] });
  await ask('q1');
  await ask('q2');
  assert.equal(sent.length, 2);
  assert.ok(!JSON.stringify(sent[1].conversation_history).includes('boom'));
});

test('only the last ten messages are sent', async () => {
  const { ask, sent } = openChat();
  for (let i = 1; i <= 8; i++) await ask(`q${i}`);
  const history = sent.at(-1).conversation_history;
  assert.equal(history.length, 10);
  assert.equal(history.at(-1).content, 'A7');
});

test('answers are rated, but "not found" is not', async () => {
  const { ask, rated } = openChat({ unanswered: [2] });
  await ask('q1');
  await ask('q2');
  assert.deepEqual(rated, [1]);
});

test('a failed rating does not block the chat', async () => {
  const { ask, sent } = openChat({ ratingFails: true });
  await ask('q1');
  await ask('q2');
  assert.equal(sent.length, 2);
});
