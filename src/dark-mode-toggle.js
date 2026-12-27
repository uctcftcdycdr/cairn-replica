const darkModeToggle = document.getElementById('dark-mode-toggle');
darkModeToggle.addEventListener('click', function() {
  document.body.classList.toggle('dark-mode-active');
});

const getCurrentWorkingDirectory = function() {
  return process.cwd();
};

console.log('Current Working Directory:', getCurrentWorkingDirectory());