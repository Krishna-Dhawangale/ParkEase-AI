const { initializeApp } = require('firebase/app');
const { getAuth, signInWithEmailAndPassword } = require('firebase/auth');

const firebaseConfig = {
  apiKey: 'AIzaSyBgNWkp9M3D8QjfxWo4LyyqONalFaH4rdQ',
  authDomain: 'parkease-ai-b2c42.firebaseapp.com',
  projectId: 'parkease-ai-b2c42'
};

const app = initializeApp(firebaseConfig);
const auth = getAuth(app);

signInWithEmailAndPassword(auth, 'prathameshdeshmukh090@gmail.com', 'testpassword')
  .then(async (userCredential) => {
    const token = await userCredential.user.getIdToken();
    console.log('Got token, calling backend...');
    
    const response = await fetch('http://localhost:8000/api/v1/auth/firebase-login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id_token: token, role: 'CUSTOMER' })
    });
    
    console.log('Backend response status:', response.status);
    const text = await response.text();
    console.log('Backend response:', text);
    process.exit(0);
  })
  .catch((error) => {
    console.error('Login failed:', error);
    process.exit(1);
  });
