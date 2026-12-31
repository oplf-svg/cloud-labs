// Every answer goes back through here. It adds what no policy that AWS provides can say: the pages may call this site,
// GitHub's API, the receiver on AWS and the arena's two addresses (once they are on file), and nothing else, so the copy on AWS
// never reaches the receiver on Azure.
// The page's own policy names both receivers, since its bytes are the same on both copies; a browser keeps to both.
// It also says which copy answered (x-copy), as every copy does, so that whoever asks the front door can tell them apart.
const policy = "connect-src 'self' https://api.github.com /* receiver *//* door */";

function handler(event) {
  const response = event.response;
  response.headers['content-security-policy'] = { value: policy };
  response.headers['x-copy'] = { value: 'aws' };
  return response;
}
