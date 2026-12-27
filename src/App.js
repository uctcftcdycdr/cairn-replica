const { render } = require('react-dom');
function App() {
  return <div>React App</div>
}

const container = document.getElementById('root');
render(<App/>, container);
