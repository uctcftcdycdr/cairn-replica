const handlebars = require('handlebars');

handlebars.registerPartial('header', '<h1>My App</h1>');

const template = handlebars.compile(require('fs').readFileSync('./templates/footer.handlebars').toString());

console.log(template());