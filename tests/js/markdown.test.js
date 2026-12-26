// How answers are turned into HTML.
const assert = require('node:assert');
const test = require('node:test');
const { loadPage, reply } = require('./page.js');

const { renderMarkdown } = loadPage(async () => reply({ documents: [] })).page.RAGFlow;

const CASES = {
  'line breaks': ['a\nb\n\nc', 'a<br>b<br><br>c'],
  'list': ['Parts:\n\n- **In**: x [[1]].\n- Out\n\nEnd',
    'Parts:<ul><li><strong>In</strong>: x [[1]].</li><li>Out</li></ul>End'],
  'list with blank lines': ['- a\n\n- b', '<ul><li>a</li><li>b</li></ul>'],
  'nested list': ['1. a\n   - b\n   - c\n2. d',
    '<ol><li value="1">a<ul><li>b</li><li>c</li></ul></li><li value="2">d</li></ol>'],
  'numbering goes on after text': ['1. a\ntext\n2. b',
    '<ol><li value="1">a</li></ol>text<ol><li value="2">b</li></ol>'],
  'item over two lines': ['- a\n  more\n- b', '<ul><li>a<br>  more</li><li>b</li></ul>'],
  'list with stars and italics': ['* a *b*\n* c', '<ul><li>a <em>b</em></li><li>c</li></ul>'],
  'change of list type': ['- a\n1. b', '<ul><li>a</li></ul><ol><li value="1">b</li></ol>'],
  'italics': ['an *important* word, (*x*)', 'an <em>important</em> word, (<em>x</em>)'],
  'multiplication is not italics': ['y = a*b + c*d', 'y = a*b + c*d'],
  'spaced multiplication': ['w * x * y', 'w * x * y'],
  'code is left alone': ['```\n- a\n1. b\n```', '<pre><code>- a\n1. b</code></pre>'],
  'minus signs and years are not lists': ['-5 is low\n2024. A year', '-5 is low<br>2024. A year'],
  'HTML is escaped': ['- <img src=x onerror=1>', '<ul><li>&lt;img src=x onerror=1&gt;</li></ul>'],
};

for (const [name, [markdown, html]] of Object.entries(CASES)) {
  test(name, () => assert.equal(renderMarkdown(markdown), html));
}

test('long answers stay fast', () => {
  const start = Date.now();
  renderMarkdown('- a\n'.repeat(5000) + ' '.repeat(5000) + 'x' + '*'.repeat(3000));
  assert.ok(Date.now() - start < 1500);
});
