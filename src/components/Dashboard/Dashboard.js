const darkModeToggle = document.createElement('button');
darkModeToggle.innerText = 'Dark Mode';
darkModeToggle.addEventListener('click', () => { document.body.classList.toggle('dark-mode'); });
document.head.appendChild(darkModeToggle);
