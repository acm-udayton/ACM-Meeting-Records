<a id="readme-top"></a>
<!-- PROJECT BADGES -->
[![Contributors](https://img.shields.io/github/contributors/acm-udayton/ACM-Meeting-Records.svg?style=for-the-badge)](https://github.com/acm-udayton/ACM-Meeting-Records/graphs/contributors)
[![GitHub stars](https://img.shields.io/github/stars/acm-udayton/ACM-Meeting-Records.svg?style=for-the-badge)](https://github.com/acm-udayton/ACM-Meeting-Records/stargazers)
[![GitHub forks](https://img.shields.io/github/forks/acm-udayton/ACM-Meeting-Records.svg?style=for-the-badge)](https://github.com/acm-udayton/ACM-Meeting-Records/network)
[![GitHub issues](https://img.shields.io/github/issues/acm-udayton/ACM-Meeting-Records.svg?style=for-the-badge)](https://github.com/acm-udayton/ACM-Meeting-Records/issues)
[![GitHub license](https://img.shields.io/github/license/acm-udayton/ACM-Meeting-Records.svg?style=for-the-badge)](https://github.com/acm-udayton/ACM-Meeting-Records/blob/main/LICENSE.txt)
[![Docker Hub](https://img.shields.io/badge/docker%20hub-2496ed?style=for-the-badge&logo=docker&logoColor=white)](https://hub.docker.com/r/acmatudayton/acm-meeting-records)
[![GHCR](https://img.shields.io/badge/ghcr-24292e?style=for-the-badge&logo=github&logoColor=white)](https://github.com/acm-udayton/ACM-Meeting-Records/pkgs/container/ACM-Meeting-Records)


<!-- PROJECT HEADER -->
<br />
<div align="center">
<h3 align="center">ACM Meeting Records</h3>
  <p align="center">
    A web app system for recording attendance and notes for ACM meetings.
    <br />
  </p>
</div>

<!-- TABLE OF CONTENTS -->
<details>
  <summary>Table of Contents</summary>
  <ol>
    <li>
      <a href="#about-the-project">About The Project</a>
      <ul>
        <li><a href="#built-with">Built With</a></li>
      </ul>
    </li>
    <li>
      <a href="#getting-started">Getting Started</a>
      <ul>
        <li><a href="#installation">Installation</a></li>
      </ul>
    </li>
    <li><a href="#usage">Usage</a></li>
    <li><a href="#roadmap">Roadmap</a></li>
    <li><a href="#license">License</a></li>
    <li><a href="#contact">Contact</a></li>
    <li><a href="#acknowledgments">Acknowledgments</a></li>
  </ol>
</details>



<!-- ABOUT THE PROJECT -->
## About The Project
<div align="center">
  <img src="docs/application-demo.png" alt="Website demo screenshot" width="60%">
</div>
<br>
This is a basic landing page for a new installation of the application.


### Built With

* Python
* Flask
* PostgreSQL
* Docker
* uv

## Project History
For a complete view of the project history, see the [CHANGELOG](docs/CHANGELOG.md) file.

<p align="right">(<a href="#readme-top">back to top</a>)</p>



<!-- GETTING STARTED -->
## Getting Started

This is an example of how you may give instructions on setting up your project locally.
To get a local copy up and running follow these simple example steps.

### Installation

Check out the <a href="https://github.com/acm-udayton/ACM-Meeting-Records/blob/main/docs/quickstart.md">quickstart guide</a> for application setup!

<p align="right">(<a href="#readme-top">back to top</a>)</p>



<!-- USAGE EXAMPLES -->
## Usage

Visit localhost:8000 on the device that is running the server. Alternatively, visit your server's IP via port 8000 from another device on the network. 

API documentation uses [Swagger UI](http://localhost:8000/openapi/swagger) by default. [Scalar](http://localhost:8000/openapi/scalar) is also available as an alternative interface to the same OpenAPI specification. See the [developer documentation](docs/DEVELOPMENT.md#flask-openapi3) for how to document API endpoints.

#### Web Application
* Accounts & Autgentication (sign up, log in, sign out, update, MFA)
* Meeting Management (create, start, end, admin-only)
* Meeting Attendance (check-in, live attendee tracking)
* Meeting Minutes (create, update, view)

#### Administrator Utilities
* PostgreSQL client-based (psql) administrator account management.
* Password hash generation.
* On-demand database backup.

<p align="right">(<a href="#readme-top">back to top</a>)</p>



<!-- ROADMAP -->
## Roadmap

See the [open issues](https://github.com/acm-udayton/ACM-Meeting-Records/issues) to add to the list of proposed features (and known issues).

<p align="right">(<a href="#readme-top">back to top</a>)</p>



<!-- CONTRIBUTING -->
## Contributing

Contributions are what make the open source community such an amazing place to learn, inspire, and create. Any contributions you make are **greatly appreciated**.

If you have a suggestion that would make this better, please fork the repo and create a pull request. You can also simply open an issue with the tag "enhancement".
Don't forget to give the project a star! Thanks again!


<p align="right">(<a href="#readme-top">back to top</a>)</p>




<!-- LICENSE -->
## License

Distributed under the MIT License. See `LICENSE.txt` for more information.

<p align="right">(<a href="#readme-top">back to top</a>)</p>



<!-- CONTACT -->
## Contact

Joseph Lefkovitz - [GitHub](https://github.com/lefkovitzj/) - [LinkedIn](https://www.linkedin.com/in/joseph-lefkovitz/)

Project Link: [https://github.com/acm-udayton/ACM-Meeting-Records](https://github.com/acm-udayton/ACM-Meeting-Records)

<p align="right">(<a href="#readme-top">back to top</a>)</p>



<!-- ACKNOWLEDGMENTS -->
## Acknowledgments

* [Flask](https://pymupdf.readthedocs.io/), which runs the web server for the application.
* [PostgreSQL](https://www.postgresql.org/), which serves as the application's databse.
* [Docker](https://docs.docker.com/), which is used for containerization of the application.

<p align="right">(<a href="#readme-top">back to top</a>)</p>
