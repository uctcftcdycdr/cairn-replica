const { explore } = require('/workspace/app/src/explore');

const runExplore = async (query) => {
  const result = await explore(query);
  console.log(result);
};

runExplore('src/components/**/*.tsx');